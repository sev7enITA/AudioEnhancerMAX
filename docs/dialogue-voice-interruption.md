# Interruzione vocale automatica in Dialogue

Apri **Dialogue → Stream preview** e scegli **Enable voice interruption**. Il browser chiede accesso al microfono. Quando rileva il parlato, Dialogue interrompe la riproduzione. Dopo una breve coda di silenzio, riprende allo stesso frame. **Turn off microphone** disattiva l’ascolto. **Interrupt audio** e **Resume audio** restano disponibili. Una pausa manuale richiede una ripresa manuale. Se spegni il microfono durante una pausa vocale, puoi riprendere con **Resume audio**.

L’app richiede cancellazione dell’eco e soppressione del rumore al browser. Il worklet confronta il microfono con il segnale riprodotto e sopprime i blocchi riconducibili all’audio di Dialogue. Una breve stima dell’eco recente tollera variazioni del ritardo tra blocchi. Il rilevatore Silero VAD usa gli stessi modelli ONNX locali già inclusi nell’app. Riceve blocchi PCM da 32 ms sul WebSocket di loopback e li elabora in memoria. Dialogue salva i metadati degli eventi e il WAV del copione sintetizzato. Il microfono si chiude quando termini o lasci la sessione. [MDN, echoCancellation](https://developer.mozilla.org/en-US/docs/Web/API/MediaTrackConstraints/echoCancellation)

## Evidenze e latenza

**Live session report** registra l’attivazione del microfono, la configurazione della cancellazione dell’eco quando comunicata dal browser, gli hash dei pesi del rilevatore, le soglie, i blocchi scartati per eco e la provenienza manuale o vocale dei comandi. Collega l’inizio e la fine del parlato ai frame di interruzione e ripresa e allo SHA-256 del PCM di Dialogue. La ripresa automatica richiede almeno 448 ms consecutivi di silenzio secondo il rilevatore.

Il collaudo usa battute sintetiche su un ingresso microfonico simulato. Misura il tempo dal primo segnale della battuta al blocco audio di interruzione e dall’ultimo segnale al blocco di ripresa. Registra anche un controllo con una copia ritardata dell’audio di Dialogue e un tono. I due esempi sono registrazioni del player con la voce sintetica di prova resa udibile nella registrazione. Il collaudo riguarda la risposta software con questi ingressi controllati. La resa con un microfono fisico dipende dal dispositivo e dall’ambiente.

Bundle macOS diretto di collaudo 4.2.16, build 4.2.17.
