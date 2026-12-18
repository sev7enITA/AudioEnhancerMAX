# Conversazione vocale locale in Dialogue

Disponibile in AudioEnhancerMAX **4.2.17**, build **4.2.18**, nella distribuzione diretta per macOS 26 o successivo con il modello di Apple Intelligence disponibile. La conversazione supporta italiano e inglese. Usa Whisper Base multilingue int8 su CPU per la trascrizione, System Language Model di macOS per le risposte e le voci compatte Alice o Samantha per la sintesi. La build include il modello di trascrizione e il rilevatore Silero. I processi di risposta e sintesi vengono avviati con la rete bloccata. [Modello di sistema Apple](https://developer.apple.com/documentation/foundationmodels/systemlanguagemodel) · [Lingue e impostazioni locali](https://developer.apple.com/documentation/foundationmodels/supporting-languages-and-locales-with-foundation-models)

## Uso

1. Apri **Tools → Text to Speech → Dialogue → Voice conversation**. Scegli la lingua e, se serve, aggiungi il contesto della sessione.
2. Avvia la conversazione e concedi l'accesso al microfono. Parla quando appare lo stato di ascolto. Il pannello mostra una trascrizione provvisoria per le battute più lunghe, poi la trascrizione finale e il testo della risposta.
3. Puoi prendere la parola durante una risposta. Dialogue interrompe la riproduzione, acquisisce la nuova battuta e risponde quando rileva la fine del parlato. Nel contesto successivo entra la risposta precedente solo dopo che il player ne ha completato la riproduzione.
4. Usa **End conversation** per chiudere acquisizione e riproduzione. **Conversation evidence** rende scaricabile il report della sessione. Anche la chiusura del pannello o il passaggio in background arrestano il microfono.

La sessione può contenere fino a 24 battute in 15 minuti. Una battuta può durare fino a circa 24 secondi. Il contesto del modello include le note opzionali e fino a otto messaggi recenti, entro 3.700 caratteri di cronologia.

## Evidenze e dati di sessione

Il microfono e le trascrizioni vengono elaborati in memoria. Il pannello mantiene il testo visibile fino all'avvio di un'altra sessione o alla chiusura della pagina. Il sintetizzatore locale usa durante il rendering una directory temporanea per il testo della sola risposta e il relativo audio, rimossa alla fine di ciascuna sintesi. L'app salva unicamente il report JSON della sessione, senza registrazioni, trascrizioni in chiaro o note. Gli hash descrivono gli input e l'audio prodotto per l'integrità della prova. Gli hash di testo non costituiscono anonimizzazione.

Il report identifica sessione, versione, build, motori, hash dei pesi di Whisper ed esito per battuta. Include lo SHA-256 del PCM inviato, il numero di frame riprodotti e i tempi di rilevamento, trascrizione, risposta, sintesi e primo audio reso. Il browser misura la latenza del primo audio sullo stesso clock dell'AudioWorklet che riceve il microfono. La versione del sistema operativo identifica il motore Apple a disposizione dell'app.

Da Development **4.2.54**, build **4.2.55**, Dialogue controlla la disponibilità dei motori prima di chiedere il microfono. La modalità di avvio **Offline** più restrittiva disabilita gli helper vocali di macOS. L’avvio Direct standard esegue gli helper di risposta e sintesi con la rete bloccata.

Dialogue firma il contenuto JSON del report con una chiave Ed25519 propria dell’installazione. Se la chiave è inaccessibile, l’interfaccia qualifica il report come non firmato. Per la verifica offline esegui il programma nel bundle e passa l’impronta ottenuta dal mittente tramite un canale indipendente.

```sh
AudioEnhancerMAX.app/Contents/MacOS/AudioEnhancerMAX \
  --verify-conversation-report conversation.json --expect-signer IMPRONTA_SHA256
```

Il risultato distingue validità della firma e corrispondenza con l’impronta. Senza l’impronta attesa la fiducia nella chiave resta da stabilire. La firma circoscrive l’attestazione al report. Identità della persona, diritti d’uso della voce e correttezza della risposta richiedono verifiche distinte.

Da Development **4.2.56**, build **4.2.57**, lo stesso controllo è disponibile in **Verify → Signed Dialogue conversation report**. Scegli il JSON e, se disponibile, indica l’impronta attesa. Verify mostra i due esiti e consente di scaricare il risultato della verifica. Il controllo opera anche con il profilo Offline restrittivo.

Da Development **4.2.58**, build **4.2.59**, puoi indicare un riferimento alla licenza della voce e scegliere l’ambito prima di avviare la sessione. Dialogue richiede entrambi i campi se ne compili uno. I valori restano fissi mentre la sessione è attiva e vengono riportati per ogni risposta sintetizzata. Se una nuova connessione si chiude prima che la sessione venga avviata, il pannello conserva la trascrizione e il report firmato precedenti.

## Metodo di collaudo

Due conversazioni con due turni ciascuna passano dal frontend a un bundle macOS diretto in esecuzione sull'Apple M3 Max. Il browser inserisce domande sintetiche nel canale del microfono e registra la propria uscita. Le domande e le risposte sono udibili negli esempi. La seconda domanda omette luogo e data, che la risposta deve recuperare dalla prima battuta.

La misura principale parte dall'ultimo segnale di parlato in ingresso, individuato con due finestre RMS consecutive di 10 ms, e termina al primo segnale della risposta sullo stesso grafo audio. Il report dell'app riporta anche il tempo dall'inizio del silenzio identificato da Silero. Le misure riguardano il percorso software, con il browser e i motori avviati, e lasciano fuori i ritardi fisici di microfono e altoparlanti.


| Lingua | Primo turno | Secondo turno | Mediana dei due turni |
| --- | ---: | ---: | ---: |
| Italiano | 3,75 s | 2,81 s | 3,28 s |
| Inglese | 3,14 s | 3,28 s | 3,21 s |

Il collaudo ha usato macOS 27.3 e Chromium 159.0.8154.6. Sui quattro turni, la trascrizione finale ha richiesto da 467 a 488 ms dopo il rilevamento della fine del parlato. Il primo segmento di risposta ha richiesto da 1,10 a 1,91 s dopo la trascrizione. Il browser ha verificato l'ordine dei pacchetti, la corrispondenza dell'hash PCM e l'uguaglianza tra il report scaricato dalla UI e quello persistito. La prova ha bloccato le richieste non locali nel browser e non ne ha osservate.

## Build diretta

Prepara lo snapshot locale di [Systran Whisper Base](https://huggingface.co/Systran/faster-whisper-base) alla revisione `ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66` prima del packaging. La build lo cerca nella cache Hugging Face oppure nella directory indicata da `AEMAX_CONVERSATION_MODEL_DIR`. Il percorso di trascrizione di Dialogue tenta solo l'accesso a pesi locali. Gli altri strumenti di trascrizione continuano a usare Whisper Medium.
