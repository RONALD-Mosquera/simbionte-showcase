'use client';

import { useState, useRef, useSyncExternalStore } from 'react';
import { Camera } from 'lucide-react';
import Image from 'next/image';
import { cn } from '@/lib/utils';
import { SimbionteLogo } from '@/components/SimbionteLogo';
import { toast } from 'sonner';

const subscribeAvatar = (callback: () => void) => {
  if (typeof window === 'undefined') return () => {};
  window.addEventListener('storage', callback);
  window.addEventListener('avatarUpdated', callback);
  return () => {
    window.removeEventListener('storage', callback);
    window.removeEventListener('avatarUpdated', callback);
  };
};

const getAvatarSnapshot = () => {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem('user_avatar');
};

export function AvatarUploader() {
  const savedAvatar = useSyncExternalStore(subscribeAvatar, getAvatarSnapshot, () => null);
  const [imageOverride, setImageOverride] = useState<string | null>(null);
  const image = imageOverride ?? savedAvatar;
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleImageUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      // 1. Resize/Compress Image using Canvas
      const img = new window.Image();
      img.src = URL.createObjectURL(file);
      img.onload = () => {
        const maxWidth = 150; // Thumbnail size
        const scale = maxWidth / img.width;
        const canvas = document.createElement('canvas');
        canvas.width = maxWidth;
        canvas.height = img.height * scale;

        const ctx = canvas.getContext('2d');
        ctx?.drawImage(img, 0, 0, canvas.width, canvas.height);

        // 0.7 quality jpeg to save more space
        const compressedBase64 = canvas.toDataURL('image/jpeg', 0.7);

        setImageOverride(compressedBase64);
        try {
          localStorage.setItem('user_avatar', compressedBase64);
          window.dispatchEvent(new Event('avatarUpdated'));
        } catch {
          toast.error("No se pudo persistir el avatar en el navegador.");
        }
      };
    }
  };

  const triggerUpload = () => {
    fileInputRef.current?.click();
  };

  return (
    <div className="relative group">
      <div 
        onClick={triggerUpload}
        className={cn(
          "w-10 h-10 rounded-full border border-white/5 flex items-center justify-center cursor-pointer overflow-hidden transition-all hover:ring-2 hover:ring-primary/50 relative",
          image ? "bg-black" : "bg-white/5"
        )}
      >
        {image ? (
          <Image src={image} alt="User Avatar" width={40} height={40} className="w-full h-full object-cover" />
        ) : (
          <SimbionteLogo showText={false} className="w-6 h-6 opacity-80" />
        )}
        
        {/* Hover overlay hint */}
        <div className="absolute inset-0 bg-black/40 flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity">
            <Camera className="w-4 h-4 text-white" />
        </div>
      </div>

      <input 
        type="file" 
        ref={fileInputRef} 
        onChange={handleImageUpload} 
        accept="image/*" 
        className="hidden" 
      />
    </div>
  );
}
