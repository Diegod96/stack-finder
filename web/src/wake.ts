/** Starts the hosted service once per page load: as soon as a visible start page is looked at, and
 *  never while the address already opens a run or the demo, which makes its own first call. */
export function wakeWhenSeen(seen: () => boolean, opensSomething: () => boolean, wake: () => void): () => void {
  let done = false;
  const look = () => {
    if (done || !seen() || opensSomething()) return;
    done = true;
    wake();
  };
  look();
  return look;
}
