// A run of sentence-ending punctuation plus any closing quotes after it. An ASCII period
// between two digits (3.14) is not a sentence end.
const SENTENCE_END = /(?:[。！？!?；;]|(?<!\d)\.|\.(?!\d))+[”’"'」』）)]*/g;

export function splitExcerptLines(text: string): string[] {
  return text
    .replace(SENTENCE_END, "$&\n")
    .split("\n")
    .map((piece) => piece.trim())
    .filter((piece) => piece.length >= 2);
}
