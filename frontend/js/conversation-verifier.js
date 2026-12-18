(() => {
    const form = document.getElementById('conversation-verification-form');
    const input = document.getElementById('conversation-verification-file');
    const pin = document.getElementById('conversation-verification-pin');
    const status = document.getElementById('conversation-verification-status');
    const result = document.getElementById('conversation-verification-result');
    const submit = form.querySelector('button[type="submit"]');
    const fileHash = document.getElementById('conversation-verified-file');
    const signerHash = document.getElementById('conversation-verified-key');
    const trustMessages = {
        unconfirmed: 'Key trust is unconfirmed.',
        'expected-key-matched': 'The expected signing key matches.',
        'expected-key-mismatch': 'The expected signing key differs.',
    };
    let verification = null;

    function clear() {
        verification = null;
        result.hidden = true;
        status.textContent = '';
    }

    form.addEventListener('input', clear);
    form.addEventListener('submit', async event => {
        event.preventDefault();
        clear();
        const file = input.files[0];
        const fingerprint = pin.value.trim().toLowerCase();
        if (!file || file.size === 0 || file.size > 256 * 1024) {
            status.textContent = 'Choose a conversation report JSON file up to 256 KiB.';
            return;
        }
        if (fingerprint && !/^[a-f0-9]{64}$/.test(fingerprint)) {
            status.textContent = 'Enter a signing key fingerprint with 64 hexadecimal characters.';
            return;
        }
        const headers = {'Content-Type':'application/octet-stream'};
        if (fingerprint) headers['X-AEMAX-Expected-Signer'] = fingerprint;
        submit.disabled = input.disabled = pin.disabled = true;
        status.textContent = 'Verifying on this Mac…';
        try {
            const response = await fetch('/api/verify/conversation-report', {method:'POST', headers, body:file});
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || 'The conversation report could not be verified.');
            verification = data;
            fileHash.textContent = data.file_sha256;
            signerHash.textContent = data.signer_sha256;
            status.textContent = 'Signature valid. ' + trustMessages[data.key_trust];
            result.hidden = false;
        } catch (error) {
            status.textContent = error.message;
        } finally {
            submit.disabled = input.disabled = pin.disabled = false;
        }
    });

    document.getElementById('conversation-verification-download').addEventListener('click', () => {
        if (!verification) return;
        const url = URL.createObjectURL(new Blob([JSON.stringify(verification, null, 2) + '\n'],
            {type:'application/json'}));
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = 'conversation-verification-' + verification.file_sha256.slice(0, 12) + '.json';
        anchor.click();
        setTimeout(() => URL.revokeObjectURL(url), 30000);
    });
})();
