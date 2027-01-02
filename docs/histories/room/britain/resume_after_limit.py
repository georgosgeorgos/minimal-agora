"""Continue debates cut off by the usage limit, replaying every genuine saved reply."""
import asyncio,json,sys
from collections import Counter
from pathlib import Path
from minimal_agora.providers.subprocess_provider import ClaudeSubprocessProvider
from minimal_agora.room.debate import Ballot,Member,Room,Turn,load_topic,transcript
ROOT=Path("/home/user/minimal-agora");CUT=Path(sys.argv[1]);OUT=ROOT/"docs/histories/room/britain"
class Resumed(Room):
    def __init__(self,old,*a,**k):
        super().__init__(*a,**k);self.old=old;self.replayed=0
        bad=Counter(f.split(":")[0] for f in old["faults"])
        # Faults are at the end, so a member's first (total - bad) replies are genuine.
        self.left={m.name:{"Ballot":3-bad[m.name+"/Ballot"],"Turn":2-bad[m.name+"/Turn"]} for m in self.members}
        self.done=Counter()
    def saved(self,me,kind):
        n=self.done[me.name,kind];self.done[me.name,kind]+=1
        if n>=self.left[me.name][kind]: return None
        self.replayed+=1
        return self.old["polls"][n][me.name] if kind=="Ballot" else self.old["turns"][n][me.name]
    async def speak(self,me):
        s=self.saved(me,"Turn");return Turn.model_validate(s) if s else await super().speak(me)
    async def vote(self,me):
        s=self.saved(me,"Ballot");return Ballot.model_validate(s) if s else await super().vote(me)
async def main():
    gate=asyncio.Semaphore(12);prov=ClaudeSubprocessProvider()
    async def one(f):
        o=OUT/f.parent.name;o.mkdir(parents=True,exist_ok=True)
        if (o/f.name).exists(): return
        old=json.loads(f.read_text());topic=load_topic(ROOT/f"scenarios/room/{old['topic']}.yaml")
        assert all("limit" in x for x in old["faults"])
        r=Resumed(old,topic,[Member(**m) for m in old["members"]],prov,o,gate=gate)
        d=await r.play();d["calls"]+=r.replayed
        d|={"seed":old["seed"],"sources":old["sources"],"mute":old["mute"],"resumed_after_limit":True}
        (o/f.name).write_text(json.dumps(d,indent=1,ensure_ascii=False));(o/f.name).with_suffix(".md").write_text(transcript(d))
        print(f.parent.name,f.stem,"replayed",r.replayed,"new",r.calls,"faults",d["faults"],flush=True)
    res=await asyncio.gather(*(one(f) for f in sorted(CUT.glob("*/*.json"))),return_exceptions=True)
    print("errors",[repr(x)[:200] for x in res if x])
asyncio.run(main())
