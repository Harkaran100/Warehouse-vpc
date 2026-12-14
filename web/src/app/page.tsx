import AdministrationConsole from "./administration-console";
import Link from "next/link";

export default function PlatformScaffoldPage() {
  return <><p style={{ padding: "0 1rem" }}><Link href="/development-review">Recorded development review</Link></p><AdministrationConsole /></>;
}
