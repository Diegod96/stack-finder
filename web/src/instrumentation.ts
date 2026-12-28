// Next runs this once, when the server starts. For a body larger than its buffer Next logs the whole
// address, with whatever the caller put in it, and has no setting for that. Say only what happened.
export function register() {
  const warn = console.warn;
  console.warn = (...said: unknown[]) =>
    typeof said[0] === "string" && said[0].startsWith("Request body exceeded ")
      ? warn("A request body was too large")
      : warn(...said);
}
