import { Link } from 'react-router-dom';
import { Card, EmptyState, buttonClasses } from '../components/ui';

/** Unknown route, or an assignment that isn't in this household. No toast: it isn't a failure to retry. */
export function NotFoundPage() {
  return <Card><EmptyState title="Not found" description="We couldn’t find that page. It may belong to another household, or it may have been removed."
    action={<Link to="/" className={buttonClasses({ touch: true })}>Back to home</Link>} /></Card>;
}
