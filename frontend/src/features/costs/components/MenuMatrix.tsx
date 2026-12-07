'use client';

import { MenuItem, MenuCategory } from '../types';
import { Card } from '@/components/ui/card';
import { cn } from '@/lib/utils';
import { Star, Dog, Grip, Puzzle, Trash2 } from 'lucide-react';

interface MenuMatrixProps {
  items: MenuItem[];
  onDeleteRecipe?: (id: string) => void;
}

const CATEGORY_CONFIG: Record<
  MenuCategory,
  {
    label: string;
    icon: React.ComponentType<{ className?: string }>;
    color: string;
    description: string;
  }
> = {
  star: {
    label: 'Estrellas',
    icon: Star,
    color: 'text-amber-400 bg-amber-400/10 border-amber-400/20',
    description: 'Alta Rentabilidad, Alta Popularidad',
  },
  plowhorse: {
    label: 'Caballos',
    icon: Grip,
    color: 'text-blue-400 bg-blue-400/10 border-blue-400/20',
    description: 'Baja Rentabilidad, Alta Popularidad',
  },
  puzzle: {
    label: 'Puzzles',
    icon: Puzzle,
    color: 'text-indigo-400 bg-indigo-400/10 border-indigo-400/20',
    description: 'Alta Rentabilidad, Baja Popularidad',
  },
  dog: {
    label: 'Perros',
    icon: Dog,
    color: 'text-neutral-400 bg-neutral-400/10 border-neutral-400/20',
    description: 'Baja Rentabilidad, Baja Popularidad',
  },
};

export function MenuMatrix({ items, onDeleteRecipe }: MenuMatrixProps) {
  const groupedItems = items.reduce(
    (acc, item) => {
      if (!acc[item.category]) acc[item.category] = [];
      acc[item.category].push(item);
      return acc;
    },
    {} as Record<MenuCategory, MenuItem[]>
  );

  const categories: MenuCategory[] = ['star', 'plowhorse', 'puzzle', 'dog'];

  return (
    <div className="space-y-4">
      <h3 className="text-xl font-semibold">Ingeniería de Menú (Matriz BCG)</h3>
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        {categories.map((category) => {
          const config = CATEGORY_CONFIG[category];
          const Icon = config.icon;
          const categoryItems = groupedItems[category] || [];

          return (
            <Card key={category} className={cn('p-4 border', config.color)}>
              <div className="flex items-center gap-2 mb-3">
                <Icon className="w-5 h-5" />
                <h4 className="font-bold">{config.label}</h4>
              </div>
              <p className="text-[10px] opacity-70 mb-4 uppercase tracking-wider">
                {config.description}
              </p>

              <div className="space-y-2">
                {categoryItems.length > 0 ? (
                  categoryItems.map((item) => (
                    <div
                      key={item.id}
                      className="bg-background/40 p-2 rounded text-sm space-y-1 group"
                    >
                      <div className="flex justify-between items-center gap-2">
                        <span className="font-medium truncate max-w-[125px]" title={item.name}>
                          {item.name}
                        </span>
                        <div className="flex items-center gap-1.5 shrink-0">
                          <span className="font-mono text-xs opacity-90">
                            {item.margin.toFixed(2)}€
                          </span>
                          {onDeleteRecipe && (
                            <button
                              type="button"
                              onClick={() => onDeleteRecipe(item.id)}
                              title="Eliminar escandallo"
                              className="opacity-0 group-hover:opacity-70 hover:!opacity-100 text-red-400 transition-opacity"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          )}
                        </div>
                      </div>
                      <div className="flex justify-between text-[11px] opacity-65 font-mono">
                        <span>Coste: {item.foodCost.toFixed(2)}€</span>
                        <span>{item.salesVolume} uds</span>
                      </div>
                    </div>
                  ))
                ) : (
                  <p className="text-xs italic opacity-50">Sin platos</p>
                )}
              </div>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
