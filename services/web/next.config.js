/** @type {import('next').NextConfig} */
const nextConfig = {
  // Emit a self-contained server bundle so the Docker runtime stage stays tiny
  // (just Node + .next/standalone). See Dockerfile.
  output: "standalone",

  // The MongoDB Node driver is a native-ish package that must not be bundled by
  // the server compiler; keep it external so `require('mongodb')` resolves at runtime.
  serverExternalPackages: ["mongodb"],

  reactStrictMode: true,
};

module.exports = nextConfig;
