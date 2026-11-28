import { Redirect } from "@/components/redirect";

/** Moved. Kept so existing links and bookmarks keep working. */
export default function MovedPage() {
  return <Redirect to="/intelligence?view=risks" message="Taking you to risks in Market Intelligence" />;
}
