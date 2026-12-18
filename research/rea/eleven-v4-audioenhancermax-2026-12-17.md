# Eleven v4 e AudioEnhancerMAX

Il trasferimento più utile è la regia per battuta. AudioEnhancerMAX 4.2.8 build 4.2.9 aggiunge un editor di dialoghi in **Text to Speech → Dialogue**. Riusa le voci installate, fa ascoltare una singola battuta e ricompone il WAV mantenendo i campioni delle battute già renderizzate quando il loro input coincide.

## Evidenza REA

Il 17 dicembre 2026 REA ha aperto la pagina pubblica con un profilo Chromium temporaneo, ha atteso il titolo e ha acquisito l'albero di accessibilità. La pagina espone quattro demo. Quella acquisita mostra un copione con due voci, indicazioni di recitazione, pause ed eventi sonori nella stessa battuta. Sono visibili i controlli per aggiunta dello speaker, stabilità, somiglianza, lingua, formato e cronologia. L'acquisizione riguarda l'interfaccia dimostrativa e le descrizioni pubbliche. I risultati acustici e le prestazioni del servizio richiedono misure a parte. [Pagina Eleven v4](https://elevenlabs.io/v4)

| Dato | Valore |
| --- | --- |
| Operazione e provider | `capture_browser_scenario`, `rea-playwright-browser-scenario` 1 |
| ID evidenza | `ev_b37f0ceddd403a2db1301d2071c286256f4606d37da64d6291ce9e315e9d7ed9` |
| SHA-256 dell'albero di accessibilità | `24c905a912ac9db299c2d115ae5ef9d855ae86249822bbb75b8a1f5e4e93ff63` |
| SHA-256 dello scenario | `aa54dbb71446a8c7d2589ab1160a9e4f14d4d1c10d56b6184750fb143076f465` |
| Copertura | URL finale e accessibilità della pagina pubblica, Chromium 159.0.8154.6 |

## Corrispondenza delle funzionalità

| Funzione documentata per Eleven v4 | Applicazione in AudioEnhancerMAX |
| --- | --- |
| Dialogo con più speaker e direzione interpretata nel contesto della scena | Il nuovo editor assegna una voce a ogni battuta. Le anteprime e il mix usano i motori locali esistenti. La sintesi con contesto condiviso tra speaker è una fase di ricerca. [Text to Dialogue](https://elevenlabs.io/docs/overview/capabilities/text-to-dialogue) |
| Tag audio per pause, intensità, reazioni ed eventi sonori | Sono disponibili due pause a durata esplicita e quattro stili. Gli stili seguono le capacità della voce selezionata. Sussurri, risate ed effetti generati richiedono una valutazione con un motore locale. Un campione già disponibile si può montare su una traccia di Project Studio. [Audio tags](https://elevenlabs.io/docs/help-center/product/core-capabilities/text-to-speech/how-do-audio-tags-work-with-eleven-v3-and-v4) |
| Continuità su testi lunghi e stabilità del timbro tra rigenerazioni | Il mix mantiene bit per bit le battute riutilizzate. Una battuta nuova o rigenerata usa la voce selezionata. Continuità di timbro, ritmo e loudness delle nuove battute richiedono prove d'ascolto e misure sui giunti. [Eleven v4](https://elevenlabs.io/v4) |
| Voice cloning, Voice Design e catalogo multilingue | Il dialogo eredita le voci macOS, Qwen3 e i profili personali offerti dalla build in uso. Restano validi i vincoli di consenso e disponibilità del motore già gestiti dall'app. L'ampiezza linguistica dipende dalle voci installate. [Annuncio Eleven v4](https://elevenlabs.io/blog/eleven-v4) |
| Dizionario di pronuncia e IPA | Il dizionario locale sostituisce termini interi con alias di lettura. Usa la corrispondenza esatta anche per le maiuscole e lascia intatto il copione. La resa IPA richiede supporto e verifica per motore. [Eleven v4](https://elevenlabs.io/v4) |
| Turbo, streaming bidirezionale e interruzioni in conversazione | Il rendering attuale è a richiesta. Una prova Turbo locale deve misurare tempo al primo audio, fattore real-time e interruzione, con motore, macchina e condizioni di avvio identificati. I valori del fornitore sono dichiarazioni sul suo servizio. [Expressive mode](https://elevenlabs.io/docs/eleven-agents/customization/voice/expressive-mode) |
| MP3, PCM e formati telefonici | Il dialogo esporta WAV PCM mono a 24 kHz. Project Studio può montare il file con altre tracce. [Eleven v4](https://elevenlabs.io/v4) |

La pagina pubblica indica 10.000 caratteri per generazione. La guida prodotto ne indica 100.000. Per AudioEnhancerMAX il limite dipende dal rendering locale verificabile. [Pagina v4](https://elevenlabs.io/v4) · [Guida Text to Speech](https://elevenlabs.io/docs/eleven-creative/playground/text-to-speech)

## Render locale

- Il dizionario usa righe `termine = forma parlata`. Le sostituzioni sono a passaggio singolo e precedono la sintesi.
- `[pause]` inserisce 350 ms, `[long pause]` 850 ms. Il mix inserisce 180 ms tra le battute. Le direttive di stile agiscono sulla resa del parlato dalla loro posizione alla direttiva successiva. Il dialogo usa il ritmo base della voce.
- **Render dialogue** riusa, nella stessa posizione, le battute il cui input effettivo coincide. **Regenerate turn** forza una nuova sintesi per quella battuta. **Render from scratch** produce un nuovo mix completo, anche se il WAV precedente è stato rimosso o modificato.
- Il report JSON identifica build, motore, voce, frame e hash SHA-256 di ciascuna battuta e del WAV, oltre al riuso dal mix precedente. Il copione e le voci del dizionario restano fuori dal report. Gli hash descrivono l'integrità dei file e della lavorazione. La revisione editoriale richiede l'ascolto.
- Limiti per mix di 24 battute, 2.000 caratteri per battuta, 12.000 caratteri complessivi e 15 minuti di audio. Il copione resta aperto nella sessione dell'editor. WAV e report sono salvati negli output locali.

## Lavoro successivo

1. Portare le battute in Project Studio come clip con identità del render. Disponibile dalla build di sviluppo 4.2.9 (4.2.10). Vedi [Dialogue in Project Studio](../../docs/studio-dialogue.md).
2. Continuità locale tra battute e scene disponibile dalla build di sviluppo 4.2.10 (4.2.11). Il confronto A/B usa copioni identici in italiano e inglese. Vedi [Continuità espressiva in Project Studio](../../docs/studio-dialogue-continuity.md).
3. La build di sviluppo 4.2.11 (4.2.12) aggiunge sei ricette di sintesi procedurale locale, clip con provenienza e confronto di scena A/B. Vedi [Effetti sonori generativi in Project Studio](../../docs/studio-effects.md). La build 4.2.12 (4.2.13) integra anche il [dizionario IPA locale in Dialogue e Studio](../../docs/studio-pronunciation-ipa.md). Sintesi neurale di effetti da testo libero e streaming restano linee di ricerca distinte.
4. La build di sviluppo 4.2.13 (4.2.14) aggiunge il doppiaggio locale di scene Studio, con testo localizzato modificabile, timing in campioni e confronto di due mix che condividono gli effetti. Vedi [Doppiaggio locale in Project Studio](../../docs/studio-dubbing.md).
5. La build di sviluppo 4.2.14 (4.2.15) riproduce le anteprime locali mentre Dialogue completa il copione o Studio miscela la timeline. I report identificano il PCM inviato e le misure dal server e dal browser. Vedi [Anteprima audio locale in streaming](../../docs/studio-streaming-preview.md).
6. La build di sviluppo 4.2.15 (4.2.16) aggiunge il canale bidirezionale di Dialogue. Il player interrompe e riprende allo stesso frame, con misure distinte per il motore audio e il server. Vedi [Dialogue in streaming bidirezionale](../../docs/dialogue-live-stream.md).
7. La build di sviluppo 4.2.16 (4.2.17) aggiunge il rilevamento locale della voce in Dialogue, con interruzione automatica e ripresa al silenzio. Vedi [Interruzione vocale automatica in Dialogue](../../docs/dialogue-voice-interruption.md).

8. La build di sviluppo 4.2.17 (4.2.18) aggiunge la conversazione vocale locale con trascrizione, risposte contestuali in italiano e inglese, interruzione vocale e report per sessione. Vedi [Conversazione vocale locale in Dialogue](../../docs/dialogue-voice-conversation.md).

## Verifica della build di sviluppo

Bundle macOS 4.2.8 build 4.2.9 con identificativo `com.fabriziodegni.audioenhancermax`, firmato ad hoc per il collaudo locale. L'interfaccia e l'API di stato hanno mostrato la stessa versione e build.

- Dal bundle, due voci macOS, Alice e Samantha, hanno generato un dialogo italiano e inglese. Anteprima, modifica del testo, rigenerazione della battuta e download sono passati dalla UI. Gli hash PCM delle battute riutilizzate coincidono prima e dopo ciascun intervento. Il WAV contiene la pausa inserita di 8.400 campioni a 24 kHz e 4.320 campioni di silenzio tra le battute.
- Il bundle ha generato via API 3,49 secondi di parlato italiano con Qwen3 VoiceDesign su Metal locale. Il report identifica il modello e coincide con lo SHA-256 del WAV.
- La suite ha concluso 264 test e 33 sottotest. L'editor è stato verificato da tastiera in apertura e a larghezze da 320 a 1.280 pixel. La prova in browser non ha registrato richieste verso origini esterne. La qualità interpretativa del parlato resta una valutazione d'ascolto.
