"""Qwen 2.1 scoped lossless prefix cache; no changes to H3 memory management."""
import torch

class PrefixCache:
    def __init__(self, store_device, dtype="default"):
        if dtype != "default":
            raise ValueError("H3 compatibility cache supports lossless default precision only")
        self.store_device = torch.device(store_device)
        self.slots = []
        self.slot = None
    def select(self, key, create=True):
        for s in self.slots:
            if s["key"].shape == key[:1].shape and torch.equal(s["key"], key[:1].to(self.store_device)):
                self.slot = s
                return True
        if not create:
            return False
        self.slot = {"key":key[:1].detach().to(self.store_device).clone(), "blocks":{}}
        self.slots.append(self.slot)
        return True
    def filled(self,n):
        return len(self.slot["blocks"]) == n
    def put(self,i,t):
        self.slot["blocks"][i] = t.detach().to(self.store_device).clone()
    def take(self,i,device,dtype,batch_size):
        return self.slot["blocks"][i].to(device=device,dtype=dtype).expand(batch_size,-1,-1,-1,-1)
    def prefetch(self,*args):
        pass
    def free(self):
        self.slots.clear()
        self.slot = None
