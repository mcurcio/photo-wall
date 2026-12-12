/**
 * The console's one address of a photo's picture (decision 0039, item 4): Central's own same-origin thumbnail
 * (central/library_routes.py `LIBRARY_THUMBNAIL`, re-encoded by Central behind the operator's sign-in). The id is
 * Photo Wall's own, so the browser never gets an Immich address. Pure.
 */
import { CONSTANTS } from "../generated/contract";

/** Central's same-origin picture of a photo (CONSTANTS.LIBRARY_THUMBNAIL_PATH): never an Immich address. */
export function thumbnailHref(assetId: string): string {
  return CONSTANTS.LIBRARY_THUMBNAIL_PATH.replace("{asset_id}", encodeURIComponent(assetId));
}
