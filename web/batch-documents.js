// 文档在当前浏览器/WebView 提取文字；只把提取后的需求发送到用户配置的助手。
import {unzipSync,strFromU8} from './vendor/batch-documents/fflate.mjs';
export const BATCH_DOCUMENT_ACCEPT='.txt,.md,.markdown,.docx,.pdf,.xlsx,.csv,.tsv,.json,.html,.htm';
const MAX_TEXT=160000;
function xml(text){const doc=new DOMParser().parseFromString(text,'application/xml');if(doc.querySelector('parsererror'))throw new Error('文档内部 XML 损坏');return doc;}
const nodes=(root,tag)=>[...root.getElementsByTagNameNS('*',tag)];
function decode(bytes){
  if(bytes[0]===255&&bytes[1]===254)return new TextDecoder('utf-16le').decode(bytes);
  if(bytes[0]===254&&bytes[1]===255)return new TextDecoder('utf-16be').decode(bytes);
  try{return new TextDecoder('utf-8',{fatal:true}).decode(bytes);}catch{return new TextDecoder('gb18030').decode(bytes);}
}
function zippedText(bytes,names){
  let total=0;
  const zip=unzipSync(bytes,{filter:entry=>{
    if(!names(entry.name))return false;
    total+=entry.originalSize;
    if(entry.originalSize>12*1024*1024||total>24*1024*1024)throw new Error('文档内部文本过大，请拆分批次');
    return true;
  }});
  return Object.fromEntries(Object.entries(zip).map(([key,value])=>[key,strFromU8(value)]));
}
function wordText(bytes){
  const parts=zippedText(bytes,name=>/^word\/(document|numbering|header\d+|footer\d+)\.xml$/.test(name));
  if(!parts['word/document.xml'])throw new Error('不是有效的 DOCX 文档');
  const doc=xml(parts['word/document.xml']),counters=new Map();
  const numbering=parts['word/numbering.xml']?xml(parts['word/numbering.xml']):null;
  const attr=(node,name)=>node?.getAttributeNS('http://schemas.openxmlformats.org/wordprocessingml/2006/main',name)||node?.getAttribute('w:'+name);
  const prefix=p=>{
    const properties=nodes(p,'numPr')[0];if(!properties)return '';
    const id=attr(nodes(properties,'numId')[0],'val'),level=Number(attr(nodes(properties,'ilvl')[0],'val')||0);
    if(id==='0')return '';
    const num=numbering&&nodes(numbering,'num').find(n=>attr(n,'numId')===id);
    const abstractId=num&&attr(nodes(num,'abstractNumId')[0],'val');
    const abstract=numbering&&nodes(numbering,'abstractNum').find(n=>attr(n,'abstractNumId')===abstractId);
    const definition=abstract&&nodes(abstract,'lvl').find(n=>Number(attr(n,'ilvl'))===level);
    const override=num&&nodes(num,'lvlOverride').find(n=>Number(attr(n,'ilvl'))===level);
    const start=Number(attr(override&&nodes(override,'startOverride')[0],'val')||attr(definition&&nodes(definition,'start')[0],'val')||1);
    const key=id+':'+level,count=counters.has(key)?counters.get(key)+1:start;counters.set(key,count);
    for(const previous of counters.keys())if(previous.startsWith(id+':')&&Number(previous.split(':')[1])>level)counters.delete(previous);
    return attr(definition&&nodes(definition,'numFmt')[0],'val')==='bullet'?'• ':`${count}. `;
  };
  const paragraphText=node=>node.localName==='t'?node.textContent:node.localName==='tab'?'\t':['br','cr'].includes(node.localName)?'\n':[...node.childNodes].map(paragraphText).join('');
  const lines=nodes(doc,'p').map(p=>prefix(p)+paragraphText(p));
  const headers=Object.keys(parts).filter(name=>/header\d+\.xml$/.test(name)).map(name=>nodes(xml(parts[name]),'p').map(paragraphText).join('\n'));
  return [...headers,...lines].join('\n');
}
function workbookText(bytes){
  const parts=zippedText(bytes,name=>/^xl\/(sharedStrings|workbook|worksheets\/sheet\d+)\.xml$/.test(name));
  const strings=parts['xl/sharedStrings.xml']?nodes(xml(parts['xl/sharedStrings.xml']),'si').map(si=>nodes(si,'t').map(t=>t.textContent).join('')):[];
  const names=parts['xl/workbook.xml']?nodes(xml(parts['xl/workbook.xml']),'sheet').map(sheet=>sheet.getAttribute('name')):[];
  return Object.keys(parts).filter(name=>name.startsWith('xl/worksheets/')).sort((a,b)=>a.localeCompare(b,undefined,{numeric:true})).map((name,index)=>{
    const rows=nodes(xml(parts[name]),'row').map(row=>nodes(row,'c').map(cell=>{
      const value=nodes(cell,'v')[0]?.textContent||'';
      return `${cell.getAttribute('r')||''}: `+(cell.getAttribute('t')==='s'?strings[Number(value)]||'':cell.getAttribute('t')==='inlineStr'?nodes(cell,'t').map(t=>t.textContent).join(''):value);
    }).join(' | '));
    return `[工作表 ${names[index]||index+1}]\n`+rows.join('\n');
  }).join('\n\n');
}
async function pdfText(bytes,onProgress){
  const pdfjs=await import('./vendor/batch-documents/pdf.mjs');
  pdfjs.GlobalWorkerOptions.workerSrc=new URL('./vendor/batch-documents/pdf.worker.mjs',import.meta.url).href;
  const task=pdfjs.getDocument({data:bytes,isEvalSupported:false,useSystemFonts:true,disableFontFace:true});
  try{
    const pdf=await task.promise,pages=[];
    for(let i=1;i<=pdf.numPages;i++){
      onProgress(`正在读取 PDF 第 ${i}/${pdf.numPages} 页`);
      const page=await pdf.getPage(i),content=await page.getTextContent();
      pages.push(content.items.map(item=>typeof item.str==='string'?item.str+(item.hasEOL?'\n':' '):'').join(''));
      if(pages.reduce((sum,text)=>sum+text.length,0)>MAX_TEXT)throw new Error('PDF 文本过长，请拆分批次');
      page.cleanup();
    }
    if(!pages.join('').trim())throw new Error('PDF 中没有可提取文字；扫描件请先 OCR，或使用 Word 文档');
    return pages.map((text,index)=>`[第 ${index+1} 页]\n${text}`).join('\n\n');
  }finally{await task.destroy();}
}
export async function readBatchDocument(file,onProgress=()=>{}){
  if(file.size>32*1024*1024)throw new Error('需求文档超过 32MB，请拆分后导入');
  const bytes=new Uint8Array(await file.arrayBuffer()),extension=file.name.split('.').pop().toLowerCase();let text;
  if(extension==='docx')text=wordText(bytes);
  else if(extension==='xlsx')text=workbookText(bytes);
  else if(extension==='pdf')text=await pdfText(bytes,onProgress);
  else if(['txt','md','markdown','csv','tsv','json'].includes(extension))text=decode(bytes);
  else if(['html','htm'].includes(extension)){
    const doc=new DOMParser().parseFromString(decode(bytes),'text/html');doc.querySelectorAll('script,style,iframe,object').forEach(node=>node.remove());
    doc.querySelectorAll('p,div,tr,li,h1,h2,h3,br').forEach(node=>node.append(doc.createTextNode('\n')));text=doc.body.textContent;
  }else throw new Error('支持 Word DOCX、PDF、Excel XLSX、TXT、Markdown、CSV、JSON 和 HTML；旧版 DOC 请另存为 DOCX。');
  text=text.replace(/^\uFEFF/,'').trim();
  if(!text)throw new Error('文档没有可读取的需求文字');
  if(text.length>MAX_TEXT)throw new Error('文档文字过长，请拆分成多个批次，不会静默截断');
  return {name:file.name,text};
}
