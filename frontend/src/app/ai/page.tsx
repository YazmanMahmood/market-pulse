import { Redirect } from "@/components/redirect";

/**
 * Moved. The findings now sit alongside the matched feed in Market
 * Intelligence, and the run and tool-call logs are in Settings → Monitoring.
 */
export default function MovedPage() {
  return <Redirect to="/intelligence?tab=findings" message="Taking you to agent findings" />;
}
