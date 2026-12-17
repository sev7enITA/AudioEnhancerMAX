# Continuità espressiva in Project Studio

In **Clip inspector → Dialogue take → Voice continuity**, puoi contrassegnare l'inizio di una scena sulla battuta selezionata e scegliere una take originale come riferimento. Il riferimento deve provenire da una battuta precedente, generata localmente con la stessa voce Qwen3 VoiceDesign, la stessa lingua e lo stesso stile. Deve durare da 2,5 a 15 secondi e usare uno stile per battuta. Per mantenere la voce al cambio di scena, scegli di nuovo lo stesso riferimento.

Con **Carry delivery from the latest matching take in this scene**, Studio aggiunge alla stessa voce di riferimento l'ultima battuta intera compatibile già rigenerata nella scena corrente. Sono idonee le battute precedenti, su tracce udibili, generate con lo stesso riferimento e stile. Il cambio di scena azzera questo contesto recente. **Preview new take** sintetizza soltanto la battuta selezionata. **Replace this clip** applica l'anteprima verificata alla revisione che l'ha prodotta.

Qwen3 Base riceve l'audio originale del riferimento e il testo parlato dopo il dizionario di pronuncia. Le pause del copione e la velocità naturale della generazione vengono conservate. La sintesi avviene sul Mac con il checkpoint Base locale e il worker senza accesso di rete. Il supporto di questa build riguarda le voci sintetiche VoiceDesign italiane e inglesi. [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS)

## Evidenze e decisioni editoriali

- Il report del mix include scena attuale, scena di generazione, revisione Studio, modello e checkpoint, seed, hash dei campioni e del testo di condizionamento, riferimento, eventuale battuta recente e stato di revisione. Il testo del copione è conservato nel progetto.
- Ogni sostituzione lascia disponibili la take precedente e il suo report. Una modifica del contesto di scena invalida la revisione editoriale locale per le clip condizionate coinvolte.
- La riapertura di un progetto ZIP ricostruisce il contesto dalle sorgenti incluse e verifica i suoi hash. Il progetto distingue la provenienza dichiarata dal pacchetto da una nuova generazione effettuata sul Mac. Per usare una take come nuovo riferimento, il progetto richiede una generazione sintetica locale.
- Ogni confronto A/B usa quattro battute in due scene e lo stesso copione nelle due versioni. La prima battuta è il riferimento e rimane identica. La seconda riprende la voce, la terza attraversa il cambio di scena e la quarta aggiunge il contesto della nuova scena. I file d'ascolto derivano dai WAV Studio con 350 ms di silenzio tra le battute e un secondo tra A e B. Ogni versione conserva l'intera durata delle battute. I report di confronto indicano gli hash dei WAV e le revisioni Studio.

## Collaudo macOS

Versione 4.2.10, build 4.2.11. Dal bundle sono stati verificati i marcatori di scena, la scelta della voce di riferimento dalla scena precedente, l'anteprima locale e l'applicazione selettiva. Nelle prove A/B, la similarità coseno media al riferimento sulle tre battute variate è passata da 0,9777 a 0,9898 per l'italiano e da 0,9690 a 0,9903 per l'inglese. La misura usa l'encoder vocale interno a Qwen3 Base. La resa interpretativa si valuta all'ascolto.

Whisper locale ha ritrovato le parole del copione inglese in entrambe le versioni. In italiano ha trascritto «fiori» per «fuori» nel riferimento comune e «aspetta» per «aspetto» nella quarta battuta della versione prima.
