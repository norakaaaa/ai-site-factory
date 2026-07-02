import type { TemplateProps } from "./index";
import styles from "./templates.module.css";

/**
 * Landing layout — hero-forward and centred, with the call to action promoted to
 * the top and repeated at the bottom. Reads well for local-services / small-business.
 */
export function LandingTemplate({ doc }: TemplateProps) {
  return (
    <article
      className={`${styles.page} ${styles.landing}`}
      data-content-type={doc.content_type}
    >
      <header className={`${styles.hero} ${styles.heroCentered}`}>
        <p className={styles.kicker}>{formatType(doc.content_type)}</p>
        <h1 className={styles.title}>{doc.title}</h1>
        <p className={styles.lede}>{doc.meta_description}</p>
        <a className={styles.ctaButton} href={doc.cta.href}>
          {doc.cta.label}
        </a>
        {doc.hero_image ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            className={styles.heroImage}
            src={doc.hero_image.url_or_data}
            alt={doc.hero_image.alt ?? ""}
          />
        ) : null}
      </header>

      <div className={styles.featureGrid}>
        {doc.sections.map((section, i) => (
          <section key={i} className={styles.feature}>
            <h2 className={styles.sectionHeading}>{section.heading}</h2>
            <p className={styles.sectionBody}>{section.body}</p>
          </section>
        ))}
      </div>

      <footer className={`${styles.ctaBlock} ${styles.ctaBlockCentered}`}>
        <a className={styles.ctaButton} href={doc.cta.href}>
          {doc.cta.label}
        </a>
      </footer>
    </article>
  );
}

function formatType(type: string): string {
  return type.replace(/-/g, " ");
}
