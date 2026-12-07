import { Suspense } from 'react';
import { RegisterForm } from '@/features/auth/components/RegisterForm';
import { SimbionteLogo } from '@/components/SimbionteLogo';

export const metadata = {
  title: 'Registro | Simbionte',
  description: 'Crea tu cuenta en Simbionte.',
};

export default function RegisterPage() {
  return (
    <div className="min-h-screen bg-black flex flex-col justify-center items-center py-12 px-4 relative overflow-hidden">
      {/* Background ambient lighting */}
      <div className="absolute bottom-0 right-0 w-[600px] h-[600px] bg-purple-900/10 blur-[120px] rounded-full pointer-events-none"></div>
      <div className="absolute top-0 left-0 w-[400px] h-[400px] bg-purple-600/10 blur-[100px] rounded-full pointer-events-none"></div>
      
      <div className="z-10 w-full max-w-xl">
        <div className="text-center mb-8 flex flex-col items-center animate-in fade-in slide-in-from-top-4 duration-700">
          <SimbionteLogo className="w-56 md:w-72 mb-2 md:mb-4" />
          <p className="text-zinc-500 font-medium tracking-wide uppercase text-xs">Registro de Operador</p>
        </div>
        
        <Suspense fallback={null}>
          <RegisterForm />
        </Suspense>
      </div>
    </div>
  );
}
