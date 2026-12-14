import AdministrationConsole from "./administration-console";
import Link from "next/link";

export default function PlatformScaffoldPage() {
  return <><div className="dv-entry"><span>Recorded analysis tools <small>Local development workspace</small></span><Link href="/development-review">Open workspace →</Link></div><AdministrationConsole /></>;
}
