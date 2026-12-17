# Dialogue in Project Studio

In Project Studio, apri un progetto e scegli **Compose dialogue**. Dopo aver generato il mix in Dialogue, seleziona **Add to Studio** e scegli il progetto di destinazione. Studio aggiunge una traccia con una clip per battuta. Il mix sorgente, l'input effettivo e i campioni PCM devono coincidere con il report di Dialogue prima che la traccia venga salvata.

Nel **Clip inspector → Dialogue take** puoi ascoltare la sorgente corrente e cambiare voce, testo, regia o dizionario. Seleziona **Preview new take**, ascolta e poi usa **Replace this clip** per applicare quella stessa anteprima. I comandi Studio per spostare, dividere, tagliare o cambiare il gain funzionano anche su queste clip.

La sostituzione conserva l'identità, la posizione, la traccia e le regolazioni della clip. Una clip che usa l'intera take adotta la durata della nuova take. Un taglio esistente resta valido finché rientra nella nuova sorgente. Se la nuova durata invade una clip vicina o rende impossibile mantenere tagli, fade o keyframe, Studio richiede di correggere la timeline o la battuta. I sottotitoli legati alla sorgente precedente restano con quella take. La cronologia consente di ripristinare la sorgente precedente.

**Mark clip reviewed** registra l'atto di revisione editoriale locale, con revisione Studio, data e SHA-256 della sorgente. Sostituzione, spostamento, taglio, regolazioni e variazioni di mute della traccia azzerano la revisione della clip coinvolta. Lo stato riguarda la clip revisionata. L'approvazione del mix completo rimane un passaggio editoriale distinto.

Il report del mix identifica la revisione Studio e lo SHA-256 del file esportato. Per ogni clip Dialogue riporta partecipazione al mix, sorgente e PCM Studio, motore e voce, hash dell'input e dei campioni generati, eventuale take precedente e stato di revisione. Il report audio omette copione e dizionario. Il progetto ZIP li include per mantenere l'editing portabile. Alla riapertura di un progetto ZIP, Studio verifica gli hash dei media e degli input, indica la provenienza dal pacchetto e richiede una nuova revisione locale delle clip.

## Collaudo locale

Versione macOS 4.2.9, build 4.2.10. La prova d'interfaccia nel bundle ha attraversato composizione, importazione di due clip, anteprima di una battuta, applicazione della take e revisione editoriale. Il cambio di take ha mantenuto proprietà e sorgente della clip adiacente. La suite ha superato 265 test e 33 sottotest.

Il campione bilingue usa due voci Qwen3 su Metal locale ed è stato esportato da Studio in revisione 3. La trascrizione locale delle due tracce ha riscontrato le parole del copione in italiano e inglese. La valutazione della resa delle voci resta all'ascolto.
