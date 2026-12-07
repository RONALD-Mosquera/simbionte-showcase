export interface Streak {
  current: number; // Current streak in days
  best: number; // Best streak ever
  lastLogDate: string; // ISO Date
  history: string[]; // List of dates where user logged in
}

export interface Badge {
  id: string;
  name: string;
  description: string;
  icon: string; // Emoji or Lucide icon name
  unlocked: boolean;
  unlockedDate?: string;
  category: 'savings' | 'efficiency' | 'consistency';
}
