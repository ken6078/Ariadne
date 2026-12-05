"""Controlled mutations of the real application, never replacement form fixtures."""
SCENARIOS=['different_values','different_instance','passive_attributes','wrapper_elements','selector_change',
           'missing_field','missing_value','invalid_input','failed_submission','persistence_failure']
VALID=set(SCENARIOS[:5])
REBIND={'wrapper_elements','selector_change'}
MUTATE=r"""scenario=>{
 window.__formFault={scenario,changes:[],active:true,blocked:0};
 const mark=s=>{if(!window.__formFault.changes.includes(s))window.__formFault.changes.push(s)};
 const mutate=()=>{
  const f=[...document.querySelectorAll('[role="dialog"] form')].find(f=>f.querySelector('input[name="hours"],input[aria-label="Hours"]'));
  if(!f)return;
  for(const e of [...f.querySelectorAll('input')]){
   if(e.dataset.formFaultApplied)continue;
   e.dataset.formFaultApplied='1';
   const name=e.name;
   if(scenario==='passive_attributes'){e.dataset.revision='2';mark('passive-field-attributes')}
   if(scenario==='wrapper_elements'){
    const box=e.parentElement;const w=document.createElement('div');
    box.before(w);w.appendChild(box);mark('passive-field-group-wrapper');
   }
   if(scenario==='selector_change'){
    e.classList.add('form-selector-revision');
    mark('exact-class-selector-changed');
   }
   if(scenario==='missing_field'&&name==='seconds'){e.remove();mark('required-seconds-removed')}
  }
 };
 new MutationObserver(mutate).observe(document.documentElement,{subtree:true,childList:true});mutate();
 document.addEventListener('click',e=>{
  const b=e.target.closest('button');
  if(window.__formFault.active&&scenario==='failed_submission'&&b?.title==='Save'&&b.closest('[role="dialog"] form')){
   e.preventDefault();e.stopImmediatePropagation();window.__formFault.blocked++;mark('submission-event-blocked');
  }
 },true);
 return window.__formFault;
}"""
