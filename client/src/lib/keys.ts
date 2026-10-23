let last = 0;

/** A key for an item of one of a form's lists, unique across them, which stays as other items come and go. */
export function newKey(): number {
  return ++last;
}
