/**
 * Words from the API as a whole sentence, for more to follow: with a full stop unless they end a sentence already. Some
 * of its reasons are sentences ("… Add it in Settings to use its models."), others not ("No client runs … any more").
 */
export function asSentence(text: string): string {
  return /[.!?]$/.test(text) ? text : `${text}.`;
}
