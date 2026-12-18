# Anteprima audio locale in streaming

In **Dialogue → Stream preview** ascolti il copione durante la generazione. **Preview turn** usa lo stesso flusso per una singola battuta. Quando il render è pronto, resta disponibile il WAV completo verificato, con il report e l'invio a Studio.

In **Project Studio → Stream mix preview** ascolti dall'inizio la revisione salvata della timeline, con tracce, effetti, gain e dissolvenze del mix. Per una clip Dialogue scegli **Clip inspector → Dialogue take → Preview new take**. La sostituzione si abilita quando l'anteprima corrisponde alla revisione corrente e il render è completo.

## Granularità e arresto

Dialogue consegna il PCM appena il motore locale termina un passaggio di sintesi. La continuità con voce di riferimento produce il blocco dopo l'elaborazione della battuta condizionata. Studio miscela il progetto a blocchi. La riproduzione usa una coda limitata nel browser. **Stop preview** interrompe riproduzione e richiesta. L'operazione di sintesi già in corso raggiunge il successivo punto di arresto.

## Misure ed evidenze

Il report JSON identifica build, sessione di preview, destinazione e formato. Registra il primo blocco PCM e il primo blocco con un campione di almeno 33 su 32768, circa −60 dBFS. Include il tempo del server locale, il frame del primo segnale, il conteggio dei campioni e lo SHA-256 del PCM inviato. In Studio, l'evidenza del mix include la revisione, l'hash del documento e gli hash delle sorgenti. Il PCM dell'anteprima Dialogue coincide con quello del WAV. Il mix Studio trasmette una rappresentazione PCM a 16 bit dello stesso mixer usato dall'esportazione.

Il report scaricato dall'interfaccia aggiunge i tempi del browser dall'azione dell'utente, il metodo usato per stimare l'uscita audio e le interruzioni osservate nella schedulazione. Sono stime dal clock audio del browser. [MDN, AudioContext.getOutputTimestamp](https://developer.mozilla.org/en-US/docs/Web/API/AudioContext/getOutputTimestamp)

Bundle macOS diretto di collaudo 4.2.14, build 4.2.15.
