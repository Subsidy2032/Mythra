"use client";

import { useState, type ReactNode } from "react";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { stillWhole, type Offer } from "@/lib/step-offer";

import styles from "./scene.module.css";

/**
 * A button that makes what it offers: at once when that costs nothing, and otherwise once it has said what it makes,
 * what that costs and with which model, what it leaves out, and the person agrees. offer: what it makes now, or null
 * for nothing, which shows no button. question: what it asks ("Make voice?"); note: what else the question says. make
 * queues what was offered. What's asked about stays as it was when the question was opened, whatever the page learns
 * while it's open, and is all that's queued.
 */
export function MakeButton({
  offer,
  question,
  note,
  make,
  className,
  title,
  disabled,
  children,
}: {
  offer: Offer | null;
  question: string;
  note?: string;
  make: (offer: Offer) => void;
  className: string;
  title: string;
  disabled: boolean;
  children: ReactNode;
}) {
  const [asked, setAsked] = useState<Offer | null>(null);
  return (
    <>
      {offer && (
        <button
          type="button"
          className={className}
          title={title}
          disabled={disabled || !offer.outputs.length}
          onClick={() => (offer.price ? setAsked(offer) : make(offer))}
        >
          {children}
        </button>
      )}
      {asked && (
        <MakeQuestion
          asked={{ ...asked, whole: stillWhole(asked, offer) }}
          question={question}
          note={note}
          make={make}
          onClose={() => setAsked(null)}
        />
      )}
    </>
  );
}

function MakeQuestion({
  asked,
  question,
  note,
  make,
  onClose,
}: {
  asked: Offer;
  question: string;
  note?: string;
  make: (offer: Offer) => void;
  onClose: () => void;
}) {
  const { outputs, whole, total, mixed, gaps, model, again, leaves } = asked;
  const several = outputs.length > 1;
  const takes = several ? "one take of each" : "one take";
  // What costs nothing beside what does calls no model, such as a keyframe cropped out of another.
  const by = model && (mixed ? `, and calls ${model} for what costs` : `, with ${model}`);
  return (
    <ConfirmDialog
      title={question}
      confirm={several ? `Make ${outputs.length}` : "Make it"}
      cancel="Not now"
      danger={false}
      onConfirm={() => make(asked)}
      onClose={onClose}
    >
      <p>
        This makes {takes}
        {by}:
      </p>
      <ul className={`${styles.summary} ${styles.prices}`} aria-label="It makes">
        {outputs.map(({ key, name, price }) => (
          <li key={key}>
            <bdi>{name}</bdi> <span className={styles.summaryCost}>{price}</span>
          </li>
        ))}
      </ul>
      {/* One output's price is all there is to it. */}
      {several && <p>{total}</p>}
      {gaps.map((gap) => (
        <p key={gap}>{gap}</p>
      ))}
      {again && <p>{again}</p>}
      {note && <p>{note}</p>}
      {leaves.length > 0 && (
        <>
          <p>It leaves these out:</p>
          <ul className={styles.waitingOnYou} aria-label="It leaves out">
            {leaves.map((left) => (
              <li key={left.reason}>
                <span>
                  <bdi>{left.outputs}</bdi>
                </span>{" "}
                {left.reason}
              </li>
            ))}
          </ul>
        </>
      )}
      {several && (
        <p>
          {whole
            ? "It stops as soon as making one fails."
            : "Each is a job of its own, so one that fails doesn't stop the others."}
        </p>
      )}
    </ConfirmDialog>
  );
}
