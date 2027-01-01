import "server-only";

import { cookies } from "next/headers";
import type { ReactNode } from "react";

import { LOADS_AGAIN, whyLeft } from "@/lib/kept";

import { Kept } from "./kept";

/**
 * A page for changing something by hand (load). Opened when what it's about isn't there, it leads elsewhere or is the
 * not-found page. Loaded again with changes in it that aren't saved, as when a job moves on, it stays as it was, and
 * says so (useGone).
 */
export async function keeping(load: () => Promise<ReactNode>): Promise<ReactNode> {
  try {
    return <Kept>{await load()}</Kept>;
  } catch (error) {
    const why = (await cookies()).has(LOADS_AGAIN) ? whyLeft(error) : null;
    if (why === null) throw error;
    return <Kept gone={why === "session" ? null : why} />;
  }
}
