import {clipVideo} from './browser-clip.js';
self.onmessage=async({data})=>{
  try{
    const file=await clipVideo(data.file,data.start,data.end,{...data.options,progress:value=>self.postMessage({progress:value})});
    self.postMessage({file});
  }catch(error){self.postMessage({error:error.message||String(error)});}
};
