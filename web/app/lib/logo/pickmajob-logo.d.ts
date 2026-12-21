export interface MountedLogo {
  el: SVGSVGElement
  /** Does nothing while a run is under way or when reduced motion is set. */
  play(): void
  destroy(): void
}

/** Replaces the content of `host` with the animated wordmark and plays it. */
export function mountLogo(host: HTMLElement, options?: { tone?: "dark" | "light" }): MountedLogo
