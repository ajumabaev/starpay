import { isLegalPublicPath, isPublicGuestBootPath } from "@/lib/public-web-paths";

/** @deprecated Use isLegalPublicPath / isPublicGuestBootPath. */
export function isLandingPublicPath(pathname: string): boolean {
  return isLegalPublicPath(pathname);
}

export { isPublicGuestBootPath };