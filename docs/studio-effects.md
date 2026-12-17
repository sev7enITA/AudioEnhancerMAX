# Effetti sonori generativi in Project Studio

Posiziona la testina e usa **Scene** nella timeline per dare un nome alla scena. **Generate effect** apre la generazione di pioggia, vento, passi, bussate, scricchiolio di porta e tuono distante. Indica punto di ingresso, durata e intensità. **Preview effect** fa ascoltare il risultato. **Add to scene** inserisce nella timeline il WAV ascoltato, su una traccia modificabile per ambiente o Foley. Le regolazioni di trim, posizione, dissolvenza e gain restano disponibili nell'ispettore.

La generazione usa sintesi procedurale stereo a 48 kHz. Combina rumore filtrato, inviluppi, risonanze ed eventi variabili sul Mac. Ogni anteprima usa un seed. Inserisci il seed riportato nel risultato per ripetere una variante con gli stessi parametri e la stessa versione del motore.

## Confronto della scena e provenienza

In **Export → Compare generated effects** scegli la scena e usa **Render both versions**. **Without effects** esclude i contributi delle clip generate dal sintetizzatore. Le due versioni condividono revisione, intervallo di campioni e regolazioni del mix. Usa i due pulsanti per commutare l'ascolto alla stessa posizione o scarica i due WAV e il report.

Il clip conserva progetto e revisione di generazione, scena, nome della ricetta, intensità, durata, seed, versioni del motore e delle librerie, e SHA-256 dei parametri, del WAV e dei campioni. **Mark effect reviewed** registra l'atto di revisione editoriale locale, legato al digest della sorgente e alla revisione Studio. Gli interventi sulla clip o sulla sua scena richiedono una nuova revisione. Il report della coppia collega ciascun WAV al suo SHA-256 e alla stessa revisione Studio.

I progetti ZIP conservano i media e i dati di generazione delle clip. La riapertura verifica l'integrità dei WAV e dei parametri. Quando le versioni delle librerie coincidono, ricalcola anche i campioni dalla ricetta. La provenienza viene segnalata come importata da un pacchetto e la clip attende una revisione editoriale locale.

## Esempio A/B

**La porta sul corridoio** è una scena italiana di 14 secondi, con due voci locali e quattro clip generate. Nella variante con effetti entrano pioggia, passi, bussate e scricchiolio della porta. Il confronto d'ascolto riproduce prima il render senza effetti, poi quello con effetti. Il secondo di silenzio tra le versioni facilita l'ascolto. I WAV Studio e il report JSON identificano la coppia originale della revisione 8. La trascrizione locale ha rilevato le stesse parole in entrambi i render.

Versione di collaudo macOS 4.2.11, build 4.2.12.
