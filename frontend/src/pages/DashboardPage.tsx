import { Link } from "react-router-dom";
import { useKnowledgeClient } from "../api/context";
import { AsyncPanel } from "../components/AsyncPanel";
import { PageHeader } from "../components/AppShell";
import { useRuntimeConfig } from "../config/context";
import { useAsyncResource } from "../hooks/useAsyncResource";

export function DashboardPage() {
  const client = useKnowledgeClient();
  const config = useRuntimeConfig();
  const resource = useAsyncResource((signal) => client.getDashboard(signal), [client]);
  return <><PageHeader eyebrow="Overview" title="Curator dashboard">Review knowledge health before making a change.</PageHeader>
    <AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>
      {resource.data && <div className="metric-grid">
        <article><span>Active records</span><strong>{resource.data.recordsByState.active}</strong><Link to="/records">Browse records</Link></article>
        <article><span>Pending reviews</span><strong>{resource.data.pendingReviews}</strong><Link to="/reviews">Open queue</Link></article>
        <article><span>Open conflicts</span><strong>{resource.data.unresolvedConflicts}</strong>{config.features.conflicts && <Link to="/conflicts">Resolve conflicts</Link>}</article>
        <article><span>Active index</span><strong className="compact">{resource.data.activeIndexRevision ?? "None"}</strong>{config.features.index && <Link to="/index">Index status</Link>}</article>
      </div>}
    </AsyncPanel></>;
}
