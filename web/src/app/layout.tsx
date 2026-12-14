import type { Metadata } from "next";
import type { ReactNode } from "react";

import "./styles.css";
import "./development.css";

export const metadata: Metadata = {
  title: "Warehouse VPC",
  description: "Warehouse visual procedure control plane",
};

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
