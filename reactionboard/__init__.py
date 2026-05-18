from .reactionboard import ReactionBoard


async def setup(bot):
    await bot.add_cog(ReactionBoard(bot))
