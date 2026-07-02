/**
 * 404 tenant page — shown for an unknown Host/tenant or a missing content doc.
 * Deliberately plain and unbranded.
 */
export default function NotFound() {
  return (
    <main
      style={{
        maxWidth: 520,
        margin: "0 auto",
        padding: "6rem 1.25rem",
        textAlign: "center",
      }}
    >
      <p
        style={{
          textTransform: "uppercase",
          letterSpacing: "0.08em",
          fontSize: "0.75rem",
          fontWeight: 600,
          color: "#888",
        }}
      >
        404
      </p>
      <h1 style={{ fontSize: "1.75rem", margin: "0.5rem 0 0.75rem" }}>Site not found</h1>
      <p style={{ color: "#666", lineHeight: 1.6 }}>
        No site is published at this address. If you are reviewing locally, open the{" "}
        <a href="/demo">demo index</a> to pick a tenant.
      </p>
    </main>
  );
}
