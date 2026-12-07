import { LoginForm } from '@/features/auth/components/LoginForm';
import { SimbionteLogo } from '@/components/SimbionteLogo';

export const metadata = {
  title: 'Iniciar Sesión | Simbionte',
  description: 'Accede a tu cuenta de Simbionte.',
};

export default function LoginPage() {
  return (
    <div className="min-h-screen bg-black flex flex-col justify-center items-center p-4 relative overflow-hidden">
      {/* Background ambient lighting */}
      <div className="absolute top-0 left-1/2 -translate-x-1/2 w-[800px] h-[400px] bg-purple-900/20 blur-[120px] rounded-full pointer-events-none"></div>
      
      <div className="z-10 w-full max-w-md">
        <div className="text-center mb-6 md:mb-10 animate-in fade-in slide-in-from-top-4 duration-700 flex flex-col items-center">
          <SimbionteLogo className="w-48 md:w-64 mb-1 md:mb-2" />
          <p className="text-zinc-500 font-medium tracking-wide uppercase text-[10px] md:text-xs mt-1">Sistema Central</p>
        </div>
        
        <LoginForm />
      </div>
    </div>
  );
}
