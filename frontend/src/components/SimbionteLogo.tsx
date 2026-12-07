import React from 'react';

interface SimbionteLogoProps extends React.SVGProps<SVGSVGElement> {
    className?: string;
    showText?: boolean;
}

export const SimbionteLogo: React.FC<SimbionteLogoProps> = ({
    className = "w-64",
    showText = true,
    ...props
}) => {
    return (
        <svg
            viewBox={showText ? "0 0 400 180" : "0 0 150 150"}
            fill="none"
            xmlns="http://www.w3.org/2000/svg"
            className={`${className} select-none`}
            {...props}
        >
            <defs>
                {/* Degradado Oficial Simbionte 2026 */}
                <linearGradient id="simbionte-gradient" x1="0%" y1="0%" x2="100%" y2="100%">
                    <stop offset="0%" stopColor="#7C3AED" />   {/* Morado Eléctrico */}
                    <stop offset="50%" stopColor="#0EA5E9" />  {/* Transición Cian/Azul */}
                    <stop offset="100%" stopColor="#00FF66" /> {/* Verde Neón */}
                </linearGradient>

                {/* Resplandor (Glow) para interfaces Dark Mode */}
                <filter id="neon-glow" x="-20%" y="-20%" width="140%" height="140%">
                    <feGaussianBlur stdDeviation="6" result="blur" />
                    <feComposite in="SourceGraphic" in2="blur" operator="over" />
                </filter>
            </defs>

            {/* Contenedor del Isotipo ('S' Geométrica) */}
            <g
                transform={showText ? "translate(125, 0)" : "translate(0, 0)"}
                filter="url(#neon-glow)"
            >
                <path
                    d="M102.5 25H47.5C35.07 25 25 35.07 25 47.5V57.5C25 69.93 35.07 80 47.5 80H82.5C89.4 80 95 85.6 95 92.5V102.5C95 109.4 89.4 115 82.5 115H25V135H82.5C94.93 135 105 124.93 105 112.5V102.5C105 90.07 94.93 80 82.5 80H47.5C40.6 80 35 74.4 35 67.5V57.5C35 50.6 40.6 45 47.5 45H102.5V25Z"
                    fill="url(#simbionte-gradient)"
                />
                {/* Detalles poligonales para simular pliegues tridimensionales */}
                <path
                    d="M102.5 25 L82.5 45 L47.5 45 L25 25 Z"
                    fill="white"
                    fillOpacity="0.1"
                />
                <path
                    d="M82.5 115 L105 135 L47.5 135 L25 115 Z"
                    fill="black"
                    fillOpacity="0.2"
                />
            </g>

            {/* Contenedor de Tipografía */}
            {showText && (
                <text
                    x="200"
                    y="170"
                    textAnchor="middle"
                    fill="#FAFAFA"
                    fontFamily="system-ui, -apple-system, sans-serif"
                    fontWeight="800"
                    fontSize="32"
                    letterSpacing="0.35em"
                    className="uppercase"
                >
                    SIMBIONTE
                </text>
            )}
        </svg>
    );
};