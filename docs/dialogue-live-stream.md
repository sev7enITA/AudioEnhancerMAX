# Dialogue in streaming bidirezionale

Apri **Dialogue → Stream preview** oppure **Preview turn**. Usa **Interrupt audio** per fermare l'ascolto e **Resume audio** per continuare dallo stesso campione. **End session** termina l'anteprima. Il flusso usa il copione di Dialogue e i comandi espliciti del player, con i motori di sintesi locali già selezionabili nel prodotto.

Il browser riceve il PCM e invia i comandi sullo stesso WebSocket. Il server accetta una connessione dalla stessa origine in loopback. Il motore audio del browser applica l'interruzione all'inizio del successivo blocco di elaborazione e conserva il cursore. Il server ferma l'invio dei blocchi e la sintesi si ferma al successivo punto di cooperazione. Una chiamata già entrata nel sintetizzatore di sistema può terminare internamente. La ripresa riapre il flusso dallo stesso cursore confermato dal browser. La coda di riproduzione è limitata a 600 ms e la sintesi può preparare solo un numero limitato di blocchi in anticipo. [MDN, AudioWorkletProcessor](https://developer.mozilla.org/en-US/docs/Web/API/AudioWorkletProcessor)

## Misura e report

**Live session report** registra versione, identificativo, esito, comandi nell'ordine ricevuto e frame esatti di interruzione e ripresa. Su una sessione completata collega lo SHA-256 del PCM trasmesso al report del render canonico, al WAV e alle evidenze di voce e dizionario. Il report della sessione omette il testo del copione. Il server conserva localmente una ricevuta con l'esito anche per le sessioni terminate dall'utente. Una sessione senza comandi o avanzamento del player si chiude dopo due minuti.

Il browser distingue il tempo dal clic alla conferma del motore audio, la stima del silenzio in uscita e il tempo di andata e ritorno del comando al server. La stima usa i timestamp di Web Audio e, quando questi sono indisponibili, la latenza dichiarata dal browser. Il collaudo registra la provenienza di ogni misura. [MDN, AudioContext.getOutputTimestamp](https://developer.mozilla.org/en-US/docs/Web/API/AudioContext/getOutputTimestamp)

**Render dialogue** completa il WAV senza riprodurlo. La precedente anteprima HTTP resta disponibile nelle configurazioni in cui Web Audio Worklet o WebSocket sono indisponibili.

Bundle macOS diretto di collaudo 4.2.15, build 4.2.16.
