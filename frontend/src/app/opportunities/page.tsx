import { Redirect } from "@/components/redirect";

/** Moved. Kept so existing links and bookmarks keep working. */
export default function MovedPage() {
  return <Redirect to="/intelligence?view=opportunities" message="Taking you to opportunities in Market Intelligence" />;
}
