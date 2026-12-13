# Edge Computing Setup

AudioEnhancerMAX can offload selected DSP filters to workers on the same trusted LAN. Workers announce their endpoints over UDP. The desktop checks each worker's certificate before exchanging health data or sending audio over HTTPS on port `8877`.

## Provision TLS

Use your LAN certificate authority, or create a dedicated one on the desktop with OpenSSL. Keep the CA private key on the desktop and use one worker certificate per device. Reserve the worker's Wi-Fi IPv4 address in DHCP so it continues to match the certificate.

To create a local CA once:

```bash
umask 077
mkdir -p "$HOME/audioenhancermax-lan"
cd "$HOME/audioenhancermax-lan"
openssl req -x509 -newkey rsa:3072 -days 3650 -subj '/CN=AudioEnhancerMAX LAN CA' \
  -keyout lan-ca.key -out lan-ca.pem \
  -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign'
```

For each worker, replace the example IP with its Wi-Fi IPv4 address:

```bash
umask 077
WORKER_IP=192.168.1.100
openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -subj '/CN=AudioEnhancerMAX Worker' \
  -keyout worker.key -out worker.csr
cat > worker.ext <<EOF_CERT
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=serverAuth
subjectAltName=IP:$WORKER_IP
EOF_CERT
openssl x509 -req -in worker.csr -CA lan-ca.pem -CAkey lan-ca.key -CAcreateserial \
  -days 365 -extfile worker.ext -out worker.pem
```

Restart the desktop with `AEMAX_WORKER_CA_FILE` set to the absolute path of `lan-ca.pem`, or place a copy named `edge-worker-ca.pem` in the AudioEnhancerMAX data directory. Normal desktop builds use `~/Library/Application Support/AudioEnhancerMAX/`, and developer checkouts use `app/` unless `AEMAX_DATA_DIR` is set. Place public CA certificates there. Keep private keys outside the desktop application data directory.

## Native Android worker

Build the app with JDK 17 or 21:

```bash
cd android-worker
export JAVA_HOME="/path/to/jdk17-or-jdk21"
export ANDROID_HOME="/path/to/android-sdk"
./gradlew assembleDebug
```

Export the worker's certificate and key as a password-protected PKCS#12 file:

```bash
openssl pkcs12 -export -in worker.pem -inkey worker.key -certfile lan-ca.pem -out worker.p12
```

1. Move `worker.p12` to the phone securely and choose **Import TLS certificate** in the worker app.
2. Enter the PKCS#12 password. The app imports the private key into Android Keystore.
3. Start the worker. On the desktop, enable trusted-LAN processing and discovery, or add the worker's IP manually.
4. Remove the transfer copy of `worker.p12` from the phone after import.

The worker's **Desktop announcement** field reports a UDP signal. The desktop marks a worker online after its HTTPS health request succeeds.

## Python worker on Termux

Run `bash setup_worker.sh` from the checkout. For a separate copy of the installer, set `WORKER_SCRIPT` to a trusted local copy of `app/services/edge_worker.py` before running it.

Copy `worker.pem` and `worker.key` to the private Termux directory, set restrictive file permissions, then start the worker:

```bash
WORKER_HOST=192.168.1.100 WORKER_TLS_CERT="$HOME/worker.pem" WORKER_TLS_KEY="$HOME/worker.key" \
  ./start_worker.sh
```

Without `WORKER_HOST`, the worker listens on loopback only. Its certificate must then cover `127.0.0.1`.

## Migrating an existing worker

Update the desktop and its workers together. Previously installed HTTP-only workers need the new worker version and a TLS identity. AudioEnhancerMAX processes a chunk locally if HTTPS delivery to a worker fails. Use the feature on a network you trust and only with devices you control.
