import Link from "next/link";

export default function DevelopmentNav({ active }: { active: "review" | "config" }) {
  return <header className="dv-topbar">
    <div className="dv-topbar-inner">
      <Link href="/" className="dv-brand" aria-label="Warehouse Vision home">
        <span className="dv-brand-mark" aria-hidden="true"><span /></span>
        <span><strong>Warehouse Vision</strong><small>OPERATIONS PLATFORM</small></span>
      </Link>
      <nav className="dv-nav" aria-label="Development workspace">
        <Link href="/development-review" aria-current={active === "review" ? "page" : undefined}>Review</Link>
        <Link href="/development-config" aria-current={active === "config" ? "page" : undefined}>Configuration</Link>
      </nav>
      <span className="dv-local-badge"><span aria-hidden="true" /> Local workspace</span>
    </div>
  </header>;
}
