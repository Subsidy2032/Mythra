import { requireUser } from "@/lib/session";

export default async function Home() {
  await requireUser();
  return <main />;
}
