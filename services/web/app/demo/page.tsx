import type { Metadata } from "next";

import { listTenants } from "@/lib/mongo";
import styles from "./demo.module.css";

// Reflects the current set of seeded tenants on each load.
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "AI Site Factory — demo index",
  description: "Seeded tenants. Hop between generated sites via the ?tenant= dev override.",
};

export default async function DemoIndex() {
  const tenants = await listTenants();

  return (
    <main className={styles.wrap}>
      <h1 className={styles.h1}>AI Site Factory</h1>
      <p className={styles.intro}>
        One deployment serves every site below. In a real deployment each tenant has its own
        domain and is resolved from the request <code>Host</code> header; on localhost
        the links use a <code>?tenant=</code> dev override so you can hop between the
        generated sites.
      </p>

      {tenants.length === 0 ? (
        <p className={styles.empty}>
          No tenants found. Seed some content into Mongo first (see scripts/seed).
        </p>
      ) : (
        <ul className={styles.list}>
          {tenants.map((t) => (
            <li key={t.id} className={styles.item}>
              <a className={styles.link} href={`/?tenant=${encodeURIComponent(t.id)}`}>
                <span className={styles.name}>{t.display_name}</span>
                <span className={styles.meta}>
                  {t.domain} · {t.template} template
                </span>
              </a>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
