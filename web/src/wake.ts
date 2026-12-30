/** Wake the service once per visit to the start page, as soon as the tab is visible. */
export function wakeWhenSeen(seen: () => boolean, wake: () => void): () => void {
  let done = false;
  const look = () => {
    if (done || !seen()) return;
    done = true;
    wake();
  };
  look();
  return look;
}
