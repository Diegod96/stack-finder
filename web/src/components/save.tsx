"use client";

import { useRef, useState } from "react";
import { Icon } from "./ui";

/** The decision as a Markdown file: read it, copy it or download it. */
export function SavePanel({ name, text }: { name: string; text: string }) {
  const box = useRef<HTMLTextAreaElement>(null);
  const [said, setSaid] = useState("");

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setSaid("Copied");
    } catch {
      box.current?.select();
      setSaid("Selected. Press copy on your keyboard");
    }
  }

  function download() {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    setSaid("Download started");
  }

  return (
    <section className="card pad" id="save" aria-labelledby="save-title">
      <div className="spread">
        <div>
          <h2 id="save-title">{name}</h2>
          <p className="sub">Always matches the answer on this page.</p>
        </div>
        <div className="row">
          <span role="status" className="sub">{said}</span>
          <button type="button" onClick={copy}>Copy</button>
          <button type="button" className="primary" onClick={download}>
            <Icon name="save" />
            Download
          </button>
        </div>
      </div>
      <textarea ref={box} readOnly value={text} aria-label="The decision as Markdown" spellCheck={false} />
    </section>
  );
}
