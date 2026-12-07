export interface ScannedDocument {
  id: string;
  file: File;
  previewUrl: string;
  status: 'scanning' | 'processing' | 'completed' | 'error';
  extractedData?: {
    type: 'invoice' | 'cash_closing';
    total: number;
    date: string;
    merchant?: string;
    confidence: number;
  };
}
