---
license: apache-2.0
---
naughty times is rank64 nsfw lora for minimax h3 fl2va base model.  

It was trained on the unpruned base model (wont likely work properly on pruned model). 

I prefer the unpruned lora on the int8/bf16 unpruned base.  The reason is that the pruned version has the adaln proj stripped away which I trained specifically, thus the pruned version is likely not nearly as good as the unpruned version.

the lora supports both T2V and I2V and was trained with a 50/50 mix

prompts should follow naughty laungage, I am sure you can figure that out.  If you need examples head to civitai