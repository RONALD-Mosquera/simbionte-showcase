export interface Bank {
  id: string;
  name: string;
  logo: string;
}

export interface BankConnection {
  id: number;
  institution_name: string;
  logo_url: string;
  is_active: boolean;
  last_sync: string;
  created_at: string;
}

export interface BankTransaction {
  id: number;
  transaction_id: string;
  date: string;
  amount: string; // Decimal string
  currency: string;
  description: string;
  category: string;
  invoice_match?: number;
}
