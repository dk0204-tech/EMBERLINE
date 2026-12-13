import type { Metadata } from 'next';
import { ChatWorkspace } from '@/components/chat/ChatWorkspace';

export const metadata: Metadata = { title: 'Workspace' };

export default function ChatPage() {
  return <ChatWorkspace />;
}
