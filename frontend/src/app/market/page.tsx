import { Redirect } from "@/components/redirect";

/** Moved. Kept so existing links and bookmarks keep working. */
export default function MovedPage() {
  return <Redirect to="/trends" message="Taking you to Industry Trends" />;
}
