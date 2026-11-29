'use strict';
// Mock DOM execution, not a rendered-browser test. No network or API key.
const fs=require('fs'),vm=require('vm'),path=require('path'),assert=require('assert');
const root=path.resolve(__dirname,'..');
const fixture=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/ui.json'),'utf8'));
const html=fs.readFileSync(path.join(root,'static/index.html'),'utf8');
const elements={};
class Element {
  constructor(id){Object.assign(this,{id,value:'',checked:false,hidden:false,textContent:'',innerHTML:'',dataset:{},options:[],listeners:{},classList:{toggle(){}}});}
  get selectedOptions(){return this.options.filter(o=>o.selected);}
  addEventListener(event,fn){this.listeners[event]=fn;}
  showModal(){this.open=true;}
  close(){this.open=false;}
}
for(const m of html.matchAll(/id="([^"]+)"/g))elements[m[1]]=new Element(m[1]);
elements.cities.options=['Sharjah','Dubai','Abu Dhabi'].map(value=>({value,selected:false}));
for(const k of ['role','experience','city','arrangement','salary']){
  elements['w-'+k]=new Element('w-'+k);elements['w-'+k].value=fixture.bootstrap.defaults.weights[k];
  elements['out-'+k]=new Element('out-'+k);
}
const writes=[];
const ctx={URL,Date,console,setInterval(){return 1},clearInterval(){},document:{
  getElementById(id){assert(elements[id],'Missing DOM element '+id);return elements[id];},
  addEventListener(){},querySelectorAll(){return [];}
},fetch:async(url,options={})=>{
  if(options.body)writes.push({url,body:JSON.parse(options.body)});
  return {ok:true,json:async()=>url==='/api/bootstrap'?fixture.bootstrap:url.startsWith('/api/suggestions')?[]:url==='/api/profile'?{saved:true}:url==='/api/rank'?fixture.status:fixture.empty};
}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(path.join(root,'static/app.js'),'utf8'),ctx);
setImmediate(async()=>{
  try {
    assert(!elements.error.textContent,elements.error.textContent);
    assert.equal(elements['setup-note'].hidden,false);
    assert.equal(elements['profile-name'].textContent,'Set up your profile');
    assert.equal(elements.salary_min.value,'');assert.equal(elements.exclude_abu_dhabi.checked,false);
    await elements['profile-open'].listeners.click();
    assert.equal(elements['p-national'].value,'unknown');assert.equal(elements['p-stage'].value,'any');
    elements['p-national'].value='no';elements['p-stage'].value='experienced';
    elements['p-years'].value='5';elements['p-skills'].value='Python, SQL';elements['p-interests'].value='software engineering';
    await elements['profile-form'].listeners.submit({preventDefault(){}});
    const saved=writes.find(w=>w.url==='/api/profile').body;
    assert.strictEqual(saved.uae_national,false);assert.equal(saved.professional_years,5);
    assert.equal(saved.career_stage,'experienced');assert.deepEqual(saved.skills,['Python','SQL']);
    assert.equal(elements['setup-note'].hidden,true);
    assert(elements.results.innerHTML.includes('Open company vacancy'));
    assert(elements.results.innerHTML.includes('&lt;script&gt;'));
    assert(!elements.results.innerHTML.includes('<script>'));
    assert(elements['query-audit'].innerHTML.includes('AI engineer UAE'));
    assert(elements['web-leads'].innerHTML.includes('Indexed test lead'));
    elements.salary_min.value='99999';elements.exclude_abu_dhabi.checked=true;
    await elements.reset.listeners.click();
    assert.equal(elements.salary_min.value,'');assert.equal(elements.exclude_abu_dhabi.checked,false);
    assert.equal(elements.cities.selectedOptions.length,0);
    elements.maximise_opportunities.checked=true;elements.ad_salary_exception.checked=true;elements.exclude_abu_dhabi.checked=true;
    const prefs=vm.runInContext('preferences()',ctx);assert(prefs.maximise_opportunities&&prefs.ad_salary_exception&&prefs.exclude_abu_dhabi);
    ctx.reviewFixture={...fixture.empty,potential_links:[{url:'https://company.example/jobs/123',title:'AI Engineer <script>bad</script>',review_status:'Indexed vacancy link — not verified',location_warning:'Confirm location',snippet:'Indexed preview',link_label:'Review vacancy'}]};
    vm.runInContext('render(reviewFixture)',ctx);assert.equal(elements['potential-section'].hidden,false);assert(elements['results-title'].textContent.includes('1 additional'));assert(!elements['potential-results'].innerHTML.includes('<script>'));
    console.log('UI contract passed: fresh setup, profile save, neutral reset, result cards, audit and escaping.');
  }catch(e){console.error(e);process.exitCode=1;}
});
