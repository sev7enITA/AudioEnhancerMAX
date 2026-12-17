# Doppiaggio locale in Project Studio

Apri un progetto con clip Dialogue e scegli **Dub scene** nella barra di Studio. Seleziona la scena e la lingua di destinazione. Ogni battuta mostra la frase sorgente e il tempo disponibile. Inserisci un testo localizzato, seleziona la voce installata e, con una voce macOS IPA, aggiungi le pronunce necessarie.

**Suggest translation** precompila le battute con i pacchetti linguistici già installati in macOS 26 o successivi. La sessione Apple non richiede download e l'helper viene eseguito con accesso alla rete disabilitato. Il testo resta modificabile. L'inserimento manuale e la sintesi con voci installate sono disponibili anche senza il traduttore. [Apple, TranslationSession con lingue installate](https://developer.apple.com/documentation/translation/translationsession/init%28installedsource%3Atarget%3A%29)

## Timing e mix

**Compare scene versions** produce due WAV dalla revisione corrente. L'ingresso e la fine di ogni clip Dialogue restano agli stessi campioni Studio. La voce procede al ritmo naturale e il silenzio riempie l'eventuale spazio residuo. Se una battuta supera il suo intervallo, Studio mostra la durata sintetizzata e lo spazio disponibile. Abbrevia il testo o scegli una voce con una dizione più breve. Se un taglio di scena attraversa una battuta, dividi la clip al marcatore.

I WAV condividono il perimetro di scena, le sorgenti degli effetti, il mix, i fade e l'automazione. Il doppiaggio sostituisce le clip Dialogue udibili. L'audio già combinato in una singola sorgente resta nel mix come le altre clip. Puoi cambiare versione allo stesso punto di ascolto. **Apply dubbed takes** salva le clip ascoltate in una nuova revisione editabile. **Undo** riapre il montaggio precedente. Le nuove take attendono una revisione editoriale locale.

## Evidenze

Il report JSON identifica la revisione e le impronte dei due WAV. Per battuta registra gli estremi in frame, la durata sintetizzata, i frame di silenzio, voce e motore, la provenienza del testo, gli hash della sorgente e del parlato. Le clip condivise documentano le sorgenti e le regolazioni degli effetti in entrambe le versioni. Il report standard della revisione doppiata include l'identificativo del confronto. Il progetto ZIP conserva sorgenti e copione e verifica il legame con la take originale all'apertura.

## Scena di collaudo

**La porta sul corridoio**, 14 secondi. Il confronto usa le battute originali italiane e le versioni inglesi lette da Samantha e Daniel. Mantiene pioggia, passi, bussate e scricchiolio della porta. Il confronto PCM conferma che i campioni esterni agli intervalli delle due battute coincidono.

Bundle macOS diretto di collaudo 4.2.13, build 4.2.14.
