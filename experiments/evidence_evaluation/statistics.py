"""Paired analysis primitives. Missing observations must never become successes."""
import math
import random
import statistics


def describe(values):
    values = list(values)
    if not values:
        return dict(n=0, mean=None, median=None, sd=None, ci95=None)
    return dict(n=len(values), mean=statistics.mean(values), median=statistics.median(values),
                sd=statistics.stdev(values) if len(values)>1 else None,
                ci95=bootstrap_mean(values) if len(values)>1 else None)


def bootstrap_mean(values, seed=20261206, samples=10000):
    rng = random.Random(seed)
    estimates = sorted(statistics.mean(rng.choices(values, k=len(values))) for _ in range(samples))
    return [estimates[int(.025*samples)], estimates[int(.975*samples)-1]]


def wilson(successes, total):
    if not total:return None
    z=1.959963984540054; p=successes/total; den=1+z*z/total
    center=(p+z*z/(2*total))/den
    half=z*math.sqrt(p*(1-p)/total+z*z/(4*total*total))/den
    return [center-half, center+half]


def mcnemar(left, right):
    if len(left)!=len(right) or not left:raise ValueError('Require complete nonempty matched pairs')
    if any(type(x) is not bool for x in [*left,*right]):raise ValueError('Binary outcomes required')
    b=sum(a and not c for a,c in zip(left,right));c=sum(not a and c for a,c in zip(left,right))
    n=b+c
    p=min(1.,2*sum(math.comb(n,k) for k in range(min(b,c)+1))/2**n) if n else 1.
    differences=[int(c)-int(a) for a,c in zip(left,right)]
    return dict(n=len(left), discordant=[b,c], p=p, risk_difference=statistics.mean(differences),
                paired_bootstrap_ci95=bootstrap_mean(differences))


def paired_cost(left, right, seed=20261206, samples=10000):
    if len(left)!=len(right) or len(left)<2:raise ValueError('Require at least two complete matched pairs')
    if any(not math.isfinite(x) or x<0 for x in [*left,*right]):raise ValueError('Costs must be finite and nonnegative')
    delta=[b-a for a,b in zip(left,right)];effect=statistics.mean(delta)
    rng=random.Random(seed)
    if len(delta)<=18:
        null=[abs(sum(d*(1 if bits & (1<<i) else -1) for i,d in enumerate(delta))/len(delta)) for bits in range(2**len(delta))]
        p=sum(v>=abs(effect)-1e-12 for v in null)/len(null)
    else:
        extreme=sum(abs(statistics.mean(d*rng.choice((-1,1)) for d in delta))>=abs(effect)-1e-12 for _ in range(samples))
        p=(1+extreme)/(1+samples)
    sd=statistics.stdev(delta)
    return dict(n=len(delta), difference=describe(delta), p=p, cohen_dz=effect/sd if sd else None,
                test='paired sign permutation; exchangeability assumption required')


def holm(pvalues):
    order=sorted(pvalues,key=pvalues.get);result={};last=0
    for i,key in enumerate(order):
        last=max(last,min(1.,pvalues[key]*(len(order)-i)));result[key]=last
    return result


def continuous_sample_size(sd_difference, expected_difference, alpha=.05, power=.8):
    # Normal approximation for planning; validate with larger pilot/simulation.
    normal=statistics.NormalDist()
    if sd_difference<0 or expected_difference<=0:raise ValueError('Require SD>=0 and prespecified positive effect')
    return max(20, math.ceil(((normal.inv_cdf(1-alpha/2)+normal.inv_cdf(power))*sd_difference/expected_difference)**2))


def break_even(cold_a, cold_c, warm_a, warm_c):
    saving=warm_a-warm_c;extra=cold_c-cold_a
    if saving<=0:return dict(reuses=None, reason='No positive measured warm saving')
    return dict(reuses=max(0,math.ceil(extra/saving)), extra_cold_cost=extra, saving_per_reuse=saving)
