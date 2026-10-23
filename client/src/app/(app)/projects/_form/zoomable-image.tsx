"use client";

import { useRef } from "react";

import styles from "./project-form.module.css";

/**
 * An image shown as a cropped thumbnail that opens whole, as large as the window allows, when pressed. Escape, the
 * Close button or a click outside the image closes it again.
 */
export function ZoomableImage({ src, alt }: { src: string; alt: string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button
        type="button"
        className={styles.zoomable}
        aria-label={`Enlarge ${alt}`}
        onClick={() => dialog.current?.showModal()}
      >
        {/* eslint-disable-next-line @next/next/no-img-element -- data and blob URLs; next/image can't optimize them */}
        <img src={src} alt={alt} />
      </button>
      <dialog
        ref={dialog}
        className={styles.lightbox}
        aria-label={alt}
        // A click on the backdrop targets the dialog itself; one on the image or the button doesn't.
        onClick={(event) => event.target === event.currentTarget && dialog.current?.close()}
      >
        {/* eslint-disable-next-line @next/next/no-img-element -- data and blob URLs; next/image can't optimize them */}
        <img src={src} alt={alt} />
        <button type="button" onClick={() => dialog.current?.close()}>
          Close
        </button>
      </dialog>
    </>
  );
}
