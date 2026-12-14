# Language of changelog entries

Read by the changelog skills. The state's `language` says which section applies; one file never mixes languages.

## Spanish Mexican (`es`)

- Sentence case in titles: capital letter only at the start and in proper nouns, no full stop at the end. Lower case after a colon, except for proper nouns.
- Angular quotes: «texto». Straight quotes only inside code.
- Italics for technical loanwords without a direct translation: *commit*, *pipeline*, *script*, *plugin*, *skill*, *pull request*, *stack*.
- Words: «archivo», not «fichero»; «carpeta», not «directorio»; «computadora», not «ordenador»; «biblioteca», not «librería»; «aplicación», not «app»; «predeterminado», not «por defecto»; «almacenamiento», not *storage*; «TI» and «IA», not «IT» and «AI»; «clúster» with its accent.
- No verbs made from English: «desplegar», not «deployar»; «compilar», not «buildear»; «depurar», not «debuggear»; «probar», not «testear»; «hacer *commit*», not «commitear».
- Avoid calques: «admitir» or «permitir» for *support*, not «soportar»; «aplicar» or «poner en práctica» for *implement*; «cambios incompatibles» for *breaking changes*; «ahora» for *currently*.
- Acronyms have no plural form: «las VM», not «las VMs».
- Start each description with a verb in the infinitive: «agregar», «corregir», «quitar», «documentar».

## International English, UK (`en`)

- British spelling: `-ise` and `-isation` (organise, standardisation), colour, behaviour, catalogue, centre; «licence» as a noun and «license» as a verb.
- Sentence case in titles, no full stop at the end.
- Straight double quotes, and no italics for technical terms.
- Start each description with a verb in the imperative: add, fix, remove, document.

## Both

Types (`feat:`, `fix:`…), dates, file names, commands and identifiers are the same in every language; put file names, commands and identifiers between backticks.
