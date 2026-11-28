import { Redirect } from "@/components/redirect";

/** Moved. Kept so existing links and bookmarks keep working. */
export default function MovedPage() {
  return <Redirect to="/settings?tab=sources" message="Taking you to collection sources in Settings" />;
}
