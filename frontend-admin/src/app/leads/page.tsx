import { redirect } from 'next/navigation';

export default function LeadsPage() {
  redirect('/leads/manage');
  return null;
}
