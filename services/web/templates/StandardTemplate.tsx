import type { TemplateProps } from "./index";
import styles from "./templates.module.css";

/**
 * Standard layout — a general multi-section page: hero, stacked content sections,
 * then a call to action. The safe default for any content type.
 */
export function StandardTemplate({ doc }: TemplateProps) {
  return (
    <article className={styles.page} data-content-type={doc.content_type}>
      <header className={styles.hero}>
        <p className={styles.kicker}>{formatType(doc.content_type)}</p>
        <h1 className={styles.title}>{doc.title}</h1>
        <p className={styles.lede}>{doc.meta_description}</p>
        {doc.hero_image ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            className={styles.heroImage}
            src={doc.hero_image.url_or_data}
            alt={doc.hero_image.alt ?? ""}
          />
        ) : null}
      </header>

      <div className={styles.sections}>
        {doc.sections.map((section, i) => (
          <section key={i} className={styles.section}>
            <h2 className={styles.sectionHeading}>{section.heading}</h2>
            <p className={styles.sectionBody}>{section.body}</p>
          </section>
        ))}
      </div>

      <footer className={styles.ctaBlock}>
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
