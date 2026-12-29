import React from 'react';
import { Choice, Switch, TermsField } from './fields';
import { REGIONS, addPlace, customPlaces, removePlace, toggleRegion } from '../../utils/discovery';

// איפה: אזורים, עיר חופשית ועבודה מרחוק. onChange({ locations } או { allow_remote })
const PlacePicker = ({ settings, onChange }) => {
  const { locations } = settings;
  const set = (next) => onChange({ locations: next });
  return (
    <div className="flex flex-col gap-5">
      <div role="group" aria-label="אזורים" className="flex flex-wrap gap-2">
        {REGIONS.map((r) => (
          <Choice key={r.value} checked={locations.includes(r.value)} onClick={() => set(toggleRegion(locations, r.value))}>{r.label}</Choice>
        ))}
      </div>
      <TermsField
        label="עיר מסוימת"
        placeholder="למשל חיפה"
        items={customPlaces(locations)}
        onAdd={(text) => set(addPlace(locations, text))}
        onRemove={(place) => set(removePlace(locations, place))}
      />
      <Switch checked={settings.allow_remote} onChange={(allow_remote) => onChange({ allow_remote })} label="גם עבודה מרחוק" hint="משרות מרחוק מחוץ לאזורים שבחרת" />
    </div>
  );
};

export default PlacePicker;
