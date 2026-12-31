/// <reference types="vite/client" />

interface ImportMetaEnv {
  /**
   * Absolute API origin for a production build, e.g. https://api.clawger.com.
   *
   * Unset in dev, where the Vite proxy forwards same-origin paths. Set at
   * build time for Vercel: a bare `/sessions` there 307-redirects to the API
   * host, and browsers strip the Authorization header across a cross-origin
   * redirect, so proxied auth could never succeed.
   */
  readonly VITE_API_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
