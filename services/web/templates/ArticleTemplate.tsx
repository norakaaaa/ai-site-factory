import type { TemplateProps } from "./index";
import styles from "./templates.module.css";

/**
 * Article layout — a narrow, long-form reading column with a byline-style header.
 * Suits education / generic SEO-article content.
 */
export function ArticleTemplate({ doc }: TemplateProps) {
  return (
    <article
      className={`${styles.page} ${styles.article}`}
      data-content-type={doc.content_type}
    >
      <header className={styles.articleHeader}>
        <p className={styles.kicker}>{formatType(doc.content_type)}</p>
        <h1 className={styles.title}>{doc.title}</h1>
        <p className={styles.lede}>{doc.meta_description}</p>
        <p className={styles.byline}>
          Generated {formatDate(doc.generated_at)} · {doc.agent_key}
        </p>
      </header>

      {doc.hero_image ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          className={styles.heroImage}
          src={doc.hero_image.url_or_data}
          alt={doc.hero_image.alt ?? ""}
        />
      ) : null}

      <div className={styles.prose}>
        {doc.sections.map((section, i) => (
          <section key={i}>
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

function formatDate(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toISOString().slice(0, 10);
}
