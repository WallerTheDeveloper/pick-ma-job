import { APP_VERSION } from "@/lib/config"

export function SiteFooter() {
  return (
    <footer className="flex flex-wrap items-center gap-x-8 gap-y-3 border-t px-[max(5vw,16px)] pt-7 pb-8 text-[14px] text-muted-foreground">
      <a href="#story" className="mr-auto flex h-[30px] items-center">
        <img src="/pickmajob-logo-primary.svg" alt="Pick Ma Job home" width={120} height={20} loading="lazy" />
      </a>
      {/* The links' padding makes them at least 24px high to click. Inline, it moves nothing. */}
      <p>
        Location data from{" "}
        <a href="https://www.geonames.org/" className="py-1 underline">
          GeoNames
        </a>
        ,{" "}
        <a href="https://creativecommons.org/licenses/by/4.0/" className="py-1 underline">
          CC BY 4.0
        </a>
      </p>
      <p>Version {APP_VERSION}</p>
    </footer>
  )
}
