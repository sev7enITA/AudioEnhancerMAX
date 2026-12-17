# Dizionario IPA in Dialogue e Project Studio

In **Tools → Text to Speech → Dialogue**, scegli una voce nel gruppo **macOS IPA voices** e apri **Pronunciation dictionary**. In Project Studio, scegli la clip e apri lo stesso dizionario in **Clip inspector → Dialogue take**. Le voci compatte rilevate sul Mac di collaudo sono Alice per l'italiano, Samantha per l'inglese statunitense e Daniel per l'inglese britannico.

Scrivi una voce per riga. Puoi usare la regola per tutte le lingue della sceneggiatura, limitare la regola alla lingua o indicare la variante della voce.

```text
Novera = /ˈnɔvera/
it-IT | Novera = /ˈnɔvera/
en-US | Novera = /ˈnoʊvəɹə/
```

La corrispondenza è esatta e distingue maiuscole e minuscole. Per uno stesso termine la variante locale ha precedenza sulla lingua, poi sulla regola generale. Una regola IPA pertinente ha precedenza sull'alias di lettura. Il sintetizzatore riceve l'annotazione sull'intervallo esatto del testo originale. Se una battuta contiene una regola corrispondente e la voce selezionata richiede alias testuali, scegli una voce macOS IPA prima di renderizzarla. Resta disponibile il dizionario **Spoken aliases** per i motori basati su testo.

Le voci IPA usano AVFAudio e le voci compatte installate. L'helper nativo è incluso nel bundle macOS diretto e viene avviato in locale con accesso di rete disabilitato. La copertura IPA e la resa fonetica dipendono dalla voce di sistema. [Apple, AVSpeechSynthesisIPANotationAttribute](https://developer.apple.com/documentation/avfaudio/avspeechsynthesisipanotationattribute)

## Verifica e tracciabilità

- Dialogue indica quante corrispondenze IPA sono state applicate. Una battuta che riusa i campioni precedenti può farlo solo se il suo input effettivo coincide. Il report registra gli hash del termine e dell'IPA, il numero di applicazioni, la variante linguistica, il motore e l'identificativo della voce.
- In Studio, ascolta **Preview new take**, poi scegli **Replace this clip** per applicare quell'anteprima verificata. La sostituzione aggiorna la sorgente della clip e il suo stato di revisione editoriale locale. Il report di esportazione collega le regole applicate al WAV e alla revisione Studio.
- Il progetto ZIP mantiene il dizionario modificabile. Alla riapertura, Studio ricostruisce le regole effettive della battuta e verifica la coerenza con gli hash registrati. I report di produzione conservano gli hash delle regole. I file dimostrativi riportano anche la frase e la pronuncia di esempio per rendere il confronto leggibile.

## Confronti d'ascolto

La guida fittizia si chiama **Novera** in entrambi i copioni. Nel secondo passaggio l'italiano usa Alice con `/ˈnɔvera/` e l'inglese usa Samantha con `/ˈnoʊvəɹə/`. Ciascun file riproduce prima la versione di base e poi la nuova take, separate da un secondo di silenzio. Ogni versione è un'esportazione Studio con la stessa frase e la stessa voce.

Un controllo fonetico separato ha fatto leggere ad Alice «torta» al posto di «pizza» e a Samantha «tea» al posto di «coffee», con testo invariato. La trascrizione locale ha rilevato le due variazioni. La scelta della pronuncia del nome resta all'ascolto.

Versione di collaudo macOS 4.2.12, build 4.2.13.
